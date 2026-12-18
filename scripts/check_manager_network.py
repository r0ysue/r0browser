"""Standalone Windows check for users who cannot update Manager yet.

From the repository root, using the Manager build's CPython 3.11:
python -m PyInstaller --onefile --windowed --noupx --paths manager --name R0Browser-NetworkCheck scripts/check_manager_network.py
"""

import ctypes
import os
import queue
import sys
import tempfile
import threading
from pathlib import Path

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'manager'))

from network_check import check


def desktop():
    path = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, path) == 0 and path.value:
        return Path(path.value)
    return Path.home() / 'Desktop'


def run(folders):
    result = check()
    report = result.report()
    for folder in folders:
        try:
            with tempfile.NamedTemporaryFile(
                prefix='R0Browser-NetworkCheck-',
                suffix='.txt',
                mode='w',
                encoding='utf-8-sig',
                dir=folder,
                delete=False,
            ) as handle:
                handle.write(report)
            return result.summary(), report, Path(handle.name)
        except OSError:
            continue
    return result.summary(), report, None


def main():
    import tkinter as tk

    ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    window.title('R0Browser  ·  网络检测')
    window.configure(bg='#fffafd', padx=26, pady=22)
    window.option_add('*Font', '{Microsoft YaHei UI} 10')
    window.option_add('*Label.Background', '#fffafd')
    window.option_add('*Label.Foreground', '#52394b')
    tk.Label(window, text='R0BROWSER    /    api.r0browser.com', fg='#963c6c').pack(anchor='w')
    width = round(window.winfo_fpixels('4.6i'))
    status = tk.Label(
        window,
        text='正在检测网络连接…',
        justify='left',
        wraplength=width,
        font=('Microsoft YaHei UI', 14, 'bold'),
    )
    status.pack(anchor='w', pady=(12, 6))
    note = tk.Label(
        window, text='检测不需要登录，报告只保存在这台电脑上。', wraplength=width, justify='left'
    )
    note.pack(anchor='w', pady=(0, 16))
    actions = tk.Frame(window, bg='#fffafd')
    actions.pack(fill='x')
    output = queue.Queue()

    def work():
        try:
            output.put(run([desktop(), Path(sys.executable).parent, Path(tempfile.gettempdir())]))
        except Exception:
            output.put(('未能完成检测', '', None))

    def display():
        if output.empty():
            window.after(100, display)
            return
        summary, report, path = output.get()
        status.config(text=summary)
        if path:
            note.config(text=f'请将下方 TXT 报告发给技术支持。\n{path}')
        elif report:
            note.config(text='文件保存失败，请复制报告发给技术支持。')
        else:
            note.config(text='请关闭窗口并重新运行检测。')

        def copy():
            window.clipboard_clear()
            window.clipboard_append(report)
            button.config(text='已复制')

        if report:
            button = tk.Button(actions, text='复制报告', command=copy, padx=14, relief='flat')
            button.pack(side='left')
        if path:
            tk.Button(
                actions,
                text='打开报告',
                command=lambda: os.startfile(path),
                padx=14,
                relief='flat',
                bg='#ed80ac',
            ).pack(side='right')

    threading.Thread(target=work, daemon=True).start()
    window.after(100, display)
    window.mainloop()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--output-dir':
        # Non-interactive packaging smoke test. No target server override.
        sys.exit(0 if run([Path(sys.argv[2])])[2] else 1)
    main()
