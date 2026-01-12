#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from datetime import datetime
import sys
import os
import traceback
import requests
import subprocess
import json
from urllib.parse import urljoin, urlparse

from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTextEdit,
    QLabel, QFileDialog, QLineEdit, QCheckBox, QProgressBar, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QTextCursor

USER_AGENT = "sourcemap-tool/1.2"
TIMEOUT = 20

# ---------------------
# 下载线程
# ---------------------
class DownloadThread(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int)
    finished_signal = Signal(list)

    def __init__(self, urls, save_dir, try_mapping):
        super().__init__()
        self.urls = urls
        self.save_dir = save_dir
        self.try_mapping = try_mapping

    def log(self, text):
        self.log_signal.emit(text)

    def run(self):
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        downloaded = []
        total = len(self.urls)

        for idx, js_url in enumerate(self.urls, start=1):
            try:
                self.log(f"[{idx}/{total}] 处理: {js_url}")

                map_url = None
                if self.try_mapping:
                    try:
                        r = session.get(js_url, timeout=TIMEOUT)
                        if r.status_code == 200:
                            for line in reversed(r.text.splitlines()):
                                if "sourceMappingURL=" in line:
                                    part = line.split("sourceMappingURL=")[-1].strip()
                                    part = part.split("*/")[0].strip()
                                    if not part.startswith("data:"):
                                        map_url = urljoin(r.url, part)
                                        self.log(f"发现 sourceMappingURL: {map_url}")
                                    break
                    except Exception as e:
                        self.log(f"[WARN] 读取 JS 内容失败: {e}")

                if not map_url:
                    map_url = js_url + ".map"
                    self.log(f"使用自动拼接 map URL: {map_url}")

                filename = os.path.basename(urlparse(map_url).path) or f"file_{idx}.js.map"
                target_path = os.path.join(self.save_dir, filename)
                self.log(f"下载中: {target_path}")

                rr = session.get(map_url, timeout=TIMEOUT, stream=True)
                if rr.status_code == 200:
                    with open(target_path, "wb") as f:
                        for chunk in rr.iter_content(8192):
                            if chunk:
                                f.write(chunk)
                    self.log(f"下载成功: {target_path}")
                    downloaded.append(target_path)
                else:
                    self.log(f"[ERROR] HTTP {rr.status_code}: {map_url}")

            except Exception:
                self.log(f"[ERROR] 未知异常:\n{traceback.format_exc()}")

            self.progress_signal.emit(idx)

        self.log("下载任务完成。")
        self.finished_signal.emit(downloaded)

# ---------------------
# 反编译线程
# ---------------------
# 在你的原来代码里，替换 ReverseThread 为下面这个：

class ReverseThread(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int)
    finished_signal = Signal()

    def __init__(self, map_files, out_dir):
        super().__init__()
        self.map_files = map_files
        self.out_dir = out_dir

    def log(self, text):
        self.log_signal.emit(text)

    def find_reverse_cmd(self):
        # 尝试 reverse-sourcemap
        try:
            r = subprocess.run(["reverse-sourcemap", "--help"], capture_output=True)
            if r.returncode in (0, 1):
                return ["reverse-sourcemap"]
        except:
            pass
        # 尝试 shuji
        try:
            r = subprocess.run(["shuji", "--help"], capture_output=True)
            if r.returncode in (0, 1):
                return ["shuji"]
        except:
            pass
        # 回退：npx 调用
        return ["npx", "@techidaily/reverse-sourcemap"]

    def run(self):
        cmd_base = self.find_reverse_cmd()
        self.log(f"使用反编译命令: {' '.join(cmd_base)}")

        total = len(self.map_files)
        for idx, mfile in enumerate(self.map_files, start=1):
            try:
                self.log(f"[{idx}/{total}] 反编译: {mfile}")
                # 正确使用 --output-dir 参数
                cmd = cmd_base + ["--output-dir", self.out_dir, mfile]
                self.log("执行命令: " + " ".join(cmd))

                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0:
                    self.log(f"反编译成功: {mfile}")
                else:
                    self.log(f"[ERROR] 反编译失败: {mfile}")
                    self.log(f"stderr: {proc.stderr.strip()}")
                    self.log(f"stdout: {proc.stdout.strip()}")

            except Exception:
                self.log(f"[ERROR] 反编译异常:\n{traceback.format_exc()}")

            self.progress_signal.emit(idx)

        self.log("全部反编译任务完成。")
        self.finished_signal.emit()


# ---------------------
# GUI 主窗口
# ---------------------
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sourcemap Downloader & Decompiler (PySide6)")
        self.setMinimumWidth(900)
        self.downloaded_maps = []

        layout = QVBoxLayout(self)

        # prefix
        hl_prefix = QHBoxLayout()
        hl_prefix.addWidget(QLabel("前缀 Prefix:"))
        self.input_prefix = QLineEdit()
        self.input_prefix.setPlaceholderText("例如：http://xxx.com/js/")
        hl_prefix.addWidget(self.input_prefix)
        layout.addLayout(hl_prefix)

        # 中间
        layout.addWidget(QLabel("中间部分（每行一个名称或路径）:"))
        self.text_links = QTextEdit()
        self.text_links.setPlaceholderText("app\nmain\nvendor")
        layout.addWidget(self.text_links)

        # suffix
        hl_suffix = QHBoxLayout()
        hl_suffix.addWidget(QLabel("后缀 Suffix:"))
        self.input_suffix = QLineEdit()
        self.input_suffix.setPlaceholderText("例如：.js.map")
        hl_suffix.addWidget(self.input_suffix)
        layout.addLayout(hl_suffix)

        # checkbox
        self.chk_try = QCheckBox("优先从 JS 内容读取 sourceMappingURL（用于输入完整 JS URL）")
        self.chk_try.setChecked(False)
        layout.addWidget(self.chk_try)

        # map目录
        hl1 = QHBoxLayout()
        hl1.addWidget(QLabel("map 保存目录:"))
        self.input_map_dir = QLineEdit()
        hl1.addWidget(self.input_map_dir)
        btn = QPushButton("选择")
        btn.clicked.connect(self.choose_map_dir)
        hl1.addWidget(btn)
        layout.addLayout(hl1)

        # out目录
        hl2 = QHBoxLayout()
        hl2.addWidget(QLabel("反编译输出目录:"))
        self.input_out_dir = QLineEdit()
        hl2.addWidget(self.input_out_dir)
        btn2 = QPushButton("选择")
        btn2.clicked.connect(self.choose_out_dir)
        hl2.addWidget(btn2)
        layout.addLayout(hl2)

        # 按钮
        hl3 = QHBoxLayout()
        self.btn_download = QPushButton("下载 sourcemap")
        self.btn_download.clicked.connect(self.start_download)
        hl3.addWidget(self.btn_download)

        self.btn_reverse = QPushButton("反编译 sourcemap")
        self.btn_reverse.clicked.connect(self.start_reverse)
        hl3.addWidget(self.btn_reverse)
        layout.addLayout(hl3)

        # 进度条
        self.progress = QProgressBar()
        layout.addWidget(self.progress)

        # 日志
        layout.addWidget(QLabel("日志:"))
        self.text_log = QTextEdit()
        self.text_log.setReadOnly(True)
        layout.addWidget(self.text_log)

    def log(self, msg):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.text_log.append(f"[{timestamp}] {msg}")
        self.text_log.moveCursor(QTextCursor.End)

    def choose_map_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择 map 保存目录")
        if d:
            self.input_map_dir.setText(d)

    def choose_out_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择反编译输出目录")
        if d:
            self.input_out_dir.setText(d)

    # ---------------------
    # 下载
    # ---------------------
    def start_download(self):
        prefix = self.input_prefix.text().strip()
        suffix = self.input_suffix.text().strip()
        lines = [x.strip() for x in self.text_links.toPlainText().splitlines() if x.strip()]
        if not lines:
            QMessageBox.warning(self, "提示", "请输入至少一行名称")
            return

        save_dir = self.input_map_dir.text().strip()
        if not save_dir:
            QMessageBox.warning(self, "提示", "请选择 map 保存目录")
            return
        os.makedirs(save_dir, exist_ok=True)

        urls = [prefix + mid + suffix for mid in lines]

        self.progress.setValue(0)
        self.progress.setMaximum(len(urls))
        self.log("开始下载 sourcemap …")

        self.thread = DownloadThread(urls, save_dir, self.chk_try.isChecked())
        self.thread.log_signal.connect(self.log)
        self.thread.progress_signal.connect(self.progress.setValue)
        self.thread.finished_signal.connect(self.download_finished)
        self.thread.start()

        self.btn_download.setEnabled(False)
        self.btn_reverse.setEnabled(False)

    def download_finished(self, maps):
        self.downloaded_maps = maps
        self.log(f"下载完成，共 {len(maps)} 个 map 文件。")
        self.btn_download.setEnabled(True)
        self.btn_reverse.setEnabled(True)

    # ---------------------
    # 反编译
    # ---------------------
    def start_reverse(self):
        out_dir = self.input_out_dir.text().strip()
        if not out_dir:
            QMessageBox.warning(self, "提示", "请选择反编译输出目录")
            return
        os.makedirs(out_dir, exist_ok=True)

        if not self.downloaded_maps:
            QMessageBox.information(self, "提示", "未检测到下载记录，将从目录扫描 *.map")
            map_dir = self.input_map_dir.text().strip()
            for root, _, files in os.walk(map_dir):
                for f in files:
                    if f.endswith(".map"):
                        self.downloaded_maps.append(os.path.join(root, f))

        if not self.downloaded_maps:
            QMessageBox.warning(self, "提示", "没有可反编译的 map 文件")
            return

        self.progress.setValue(0)
        self.progress.setMaximum(len(self.downloaded_maps))
        self.log("开始反编译 sourcemap …")

        self.thread = ReverseThread(self.downloaded_maps, out_dir)
        self.thread.log_signal.connect(self.log)
        self.thread.progress_signal.connect(self.progress.setValue)
        self.thread.finished_signal.connect(lambda: self.reverse_finished(out_dir))
        self.thread.start()

        self.btn_download.setEnabled(False)
        self.btn_reverse.setEnabled(False)

    def reverse_finished(self, out_dir):
        self.log(f"反编译完成，结果已输出到：{out_dir}")
        self.btn_download.setEnabled(True)
        self.btn_reverse.setEnabled(True)

# ---------------------
# main
# ---------------------
if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())
