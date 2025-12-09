import sys
import os
import shutil
import time
import ctypes
import winreg  # 用于注册表操作
from collections import defaultdict
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem,
                             QFileDialog, QLabel, QProgressBar, QSplitter, QMessageBox,
                             QMenu, QStyle, QFrame, QComboBox, QTabWidget, QTableWidget,
                             QTableWidgetItem, QHeaderView, QAbstractItemView, QScrollArea,
                             QSizePolicy, QStyleFactory, QSpacerItem, QFileSystemModel, QTreeView,
                             QToolBar, QAction, QLineEdit, QGridLayout, QActionGroup, QToolButton, QToolTip)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QUrl, QStorageInfo, QDateTime, QSize, QDir, QRect, QPoint, QMimeData
from PyQt5.QtGui import QDesktopServices, QFont, QColor, QIcon, QBrush, QPalette, QPainter, QPen, QDrag

# --- Matplotlib 绘图库 ---
import matplotlib

matplotlib.use('Qt5Agg')
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
import matplotlib.patches as patches

# ==========================================
# 【全局配置】
# ==========================================
plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'Arial']
plt.rcParams['axes.unicode_minus'] = False


# --- 工具函数 ---
def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False


def format_bytes(size):
    power = 2 ** 10
    n = 0
    power_labels = {0: 'B', 1: 'KB', 2: 'MB', 3: 'GB', 4: 'TB'}
    while size > power:
        size /= power
        n += 1
    return f"{size:.2f} {power_labels[n]}"


def format_time(timestamp):
    if timestamp == 0: return ""
    return QDateTime.fromSecsSinceEpoch(int(timestamp)).toString("yyyy/MM/dd HH:mm")


# --- 自定义排序项 ---
class SortableTreeWidgetItem(QTreeWidgetItem):
    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        key1 = self.data(column, Qt.UserRole)
        key2 = other.data(column, Qt.UserRole)
        if key1 is not None and key2 is not None:
            return key1 < key2
        return self.text(column) < other.text(column)


# --- 自定义驱动器进度条组件 ---
class DriveUsageWidget(QWidget):
    def __init__(self, percent, free_bytes, total_bytes, is_dark=False, parent=None):
        super().__init__(parent)
        self.percent = percent
        self.free_bytes = free_bytes
        self.total_bytes = total_bytes
        self.is_dark = is_dark
        self.percent_color = "#52c41a"  # Green
        if percent > 90:
            self.percent_color = "#ff4d4f"
        elif percent > 75:
            self.percent_color = "#faad14"

    def set_dark_mode(self, is_dark):
        self.is_dark = is_dark
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()

        bg_color = QColor("#3a3a3a") if self.is_dark else QColor("#e0e0e0")
        text_color = QColor("#ffffff") if self.is_dark else QColor("#333333")

        # 背景槽
        painter.setPen(Qt.NoPen)
        painter.setBrush(bg_color)
        painter.drawRoundedRect(rect, 4, 4)

        # 进度条
        prog_width = int(rect.width() * (self.percent / 100))
        if prog_width > 0:
            painter.setBrush(QColor(self.percent_color))
            painter.drawRoundedRect(0, 0, prog_width, rect.height(), 4, 4)

        # 文字
        painter.setPen(text_color)

        font_main = self.font()
        font_main.setPointSize(10)
        font_main.setBold(True)
        painter.setFont(font_main)

        text_rect_top = QRect(rect.left() + 8, rect.top() + 4, rect.width() - 16, rect.height() // 2)
        painter.drawText(text_rect_top, Qt.AlignLeft | Qt.AlignVCenter, f"{self.percent:.1f}% 使用")

        font_sub = self.font()
        font_sub.setPointSize(9)
        painter.setFont(font_sub)
        text_rect_bottom = QRect(rect.left() + 8, rect.top() + rect.height() // 2, rect.width() - 16,
                                 rect.height() // 2 - 2)
        detail_text = f"{format_bytes(self.free_bytes)} 可用 / {format_bytes(self.total_bytes)}"
        painter.drawText(text_rect_bottom, Qt.AlignLeft | Qt.AlignVCenter, detail_text)


# --- 后台扫描线程 ---
class ScannerWorker(QThread):
    finished_signal = pyqtSignal(list, float, int, int, dict)
    error_signal = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.is_running = True
        self.extension_stats = defaultdict(lambda: {'size': 0, 'count': 0})

    def run(self):
        try:
            if not os.path.exists(self.path):
                self.error_signal.emit("路径不存在")
                return

            result_data = []
            total_scanned_size = 0
            total_files = 0
            total_folders = 0
            self.extension_stats.clear()

            try:
                with os.scandir(self.path) as it:
                    for entry in it:
                        if not self.is_running: break

                        item_info = {
                            'name': entry.name,
                            'path': entry.path,
                            'type': 'file',
                            'size': 0,
                            'file_count': 0,
                            'folder_count': 0,
                            'mtime': 0,
                            'ctime': 0
                        }

                        try:
                            stat = entry.stat()
                            item_info['mtime'] = stat.st_mtime
                            item_info['ctime'] = stat.st_ctime

                            if entry.is_file(follow_symlinks=False):
                                size = stat.st_size
                                item_info['size'] = size
                                item_info['type'] = 'file'
                                item_info['file_count'] = 1
                                total_files += 1
                                self.record_extension(entry.name, size)
                            elif entry.is_dir(follow_symlinks=False):
                                item_info['type'] = 'folder'
                                d_size, d_files, d_folders = self.get_dir_stats(entry.path)
                                item_info['size'] = d_size
                                item_info['file_count'] = d_files
                                item_info['folder_count'] = d_folders + 1
                                total_files += d_files
                                total_folders += 1
                        except (PermissionError, OSError):
                            continue

                        total_scanned_size += item_info['size']
                        result_data.append(item_info)
            except PermissionError:
                self.error_signal.emit(f"无法访问路径 (权限不足): {self.path}")
                return

            if self.is_running:
                result_data.sort(key=lambda x: x['size'], reverse=True)
                self.finished_signal.emit(result_data, total_scanned_size, total_files, total_folders,
                                          self.extension_stats.copy())

        except Exception as e:
            if self.is_running:
                self.error_signal.emit(str(e))

    def record_extension(self, filename, size):
        ext = os.path.splitext(filename)[1].lower()
        if not ext: ext = "无扩展名"
        self.extension_stats[ext]['size'] += size
        self.extension_stats[ext]['count'] += 1

    def get_dir_stats(self, start_path):
        t_size = 0
        t_files = 0
        t_folders = 0
        try:
            stack = [start_path]
            while stack:
                if not self.is_running: return 0, 0, 0
                current_path = stack.pop()
                try:
                    with os.scandir(current_path) as it:
                        for entry in it:
                            try:
                                if entry.is_file(follow_symlinks=False):
                                    size = entry.stat().st_size
                                    t_size += size
                                    t_files += 1
                                    self.record_extension(entry.name, size)
                                elif entry.is_dir(follow_symlinks=False):
                                    t_folders += 1
                                    stack.append(entry.path)
                            except (PermissionError, OSError):
                                continue
                except (PermissionError, OSError):
                    continue
        except Exception:
            pass
        return t_size, t_files, t_folders

    def stop(self):
        self.is_running = False


# --- 图表组件 ---
class DiskUsageChart(FigureCanvas):
    def __init__(self, parent=None, width=5, height=4, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.ax = self.fig.add_subplot(111)
        self.fig.subplots_adjust(left=0.02, right=0.65, top=0.95, bottom=0.05)
        super(DiskUsageChart, self).__init__(self.fig)
        self.setParent(parent)
        self.current_data = []
        self.total_size = 0
        self.text_color = '#333'
        self.ax.text(0.5, 0.5, "等待分析数据...", ha='center', va='center', color=self.text_color)
        self.ax.axis('off')
        self.colors = ['#5c9aff', '#ff7f50', '#87cefa', '#dda0dd', '#90ee90', '#f08080', '#20b2aa', '#778899']

    def set_theme(self, is_dark):
        bg_color = '#2d2d2d' if is_dark else '#ffffff'
        self.text_color = '#ffffff' if is_dark else '#333333'
        self.fig.patch.set_facecolor(bg_color)
        self.ax.set_facecolor(bg_color)
        self.update_chart(self.current_data, self.total_size, getattr(self, 'last_chart_type', 'pie'))

    def update_chart(self, data, total_size, chart_type="pie"):
        self.current_data = data
        self.total_size = total_size
        self.last_chart_type = chart_type
        self.ax.clear()
        self.ax.set_aspect('auto')
        self.ax.axis('off')

        if not data or total_size == 0:
            self.ax.text(0.5, 0.5, "空目录或未扫描", ha='center', va='center', color=self.text_color)
            self.draw()
            return

        if chart_type == "pie":
            self.draw_donut_chart()
        else:
            self.draw_treemap()
        self.draw()

    def draw_donut_chart(self):
        top_n = self.current_data[:12]
        others = self.current_data[12:]
        labels = [item['name'] for item in top_n]
        sizes = [item['size'] for item in top_n]
        colors = [self.colors[i % len(self.colors)] for i in range(len(top_n))]

        other_size = sum(item['size'] for item in others)
        if other_size > 0:
            labels.append("其他")
            sizes.append(other_size)
            colors.append('#d3d3d3')

        wedges, texts, autotexts = self.ax.pie(
            sizes, labels=None, autopct='%1.1f%%', startangle=90, colors=colors,
            pctdistance=0.85, wedgeprops={'width': 0.4, 'edgecolor': 'w'}
        )
        plt.setp(autotexts, size=8, weight="bold", color="white")

        leg = self.ax.legend(wedges, labels, title="Top Items", loc="center left", bbox_to_anchor=(1.05, 0.5),
                             frameon=False)
        plt.setp(leg.get_title(), color=self.text_color, fontsize=10, fontweight='bold')
        for text in leg.get_texts():
            plt.setp(text, color=self.text_color, fontsize=10)

        self.ax.text(0, 0, format_bytes(self.total_size), ha='center', va='center', fontsize=10, fontweight='bold',
                     color=self.text_color)
        self.ax.axis('equal')

    def draw_treemap(self):
        self.ax.set_aspect('auto')
        self.ax.set_xlim(0, 100)
        self.ax.set_ylim(0, 100)
        draw_data = self.current_data[:20]

        def recursive_draw(rect, items, depth=0):
            if not items: return
            x, y, w, h = rect
            item = items[0]
            rest_items = items[1:]

            current_group_total = item['size'] + sum(i['size'] for i in rest_items)
            if current_group_total == 0: return

            ratio = item['size'] / current_group_total
            color = self.colors[depth % len(self.colors)]
            if item['type'] == 'file': color = '#b0b0b0'

            if depth % 2 == 0:
                split_w = w * ratio
                self.ax.add_patch(patches.Rectangle((x, y), split_w, h, lw=1, edgecolor='white', facecolor=color))
                if split_w > 8 and h > 8:
                    self.ax.text(x + split_w / 2, y + h / 2, item['name'], ha='center', va='center', fontsize=9,
                                 color='white', clip_on=True)
                recursive_draw((x + split_w, y, w - split_w, h), rest_items, depth + 1)
            else:
                split_h = h * ratio
                self.ax.add_patch(patches.Rectangle((x, y), w, split_h, lw=1, edgecolor='white', facecolor=color))
                if w > 8 and split_h > 8:
                    self.ax.text(x + w / 2, y + split_h / 2, item['name'], ha='center', va='center', fontsize=9,
                                 color='white', clip_on=True)
                recursive_draw((x, y + split_h, w, h - split_h), rest_items, depth + 1)

        recursive_draw((0, 0, 100, 100), draw_data)


# --- 可拖拽的面包屑按钮 ---
class DraggableButton(QPushButton):
    def __init__(self, text, path, parent=None):
        super().__init__(text, parent)
        self.path = path
        self.setCursor(Qt.PointingHandCursor)

    def mouseMoveEvent(self, e):
        if e.buttons() != Qt.LeftButton: return
        mime = QMimeData()
        mime.setText(self.path)
        mime.setUrls([QUrl.fromLocalFile(self.path)])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec_(Qt.CopyAction)
        super().mouseMoveEvent(e)


# --- 面包屑导航栏 ---
class BreadcrumbBar(QWidget):
    path_clicked = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(4)
        self.layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def set_path(self, path, is_dark=False):
        while self.layout.count():
            item = self.layout.takeAt(0)
            if item.widget(): item.widget().deleteLater()

        if not path: return

        path = os.path.normpath(path)
        parts = path.split(os.sep)
        if parts[-1] == '': parts.pop()

        text_color = "#ccc" if is_dark else "#333"
        hover_bg = "#555" if is_dark else "#e0e0e0"

        current_build_path = ""
        for i, part in enumerate(parts):
            if not part: continue
            if i == 0 and ':' in part:
                current_build_path = part + os.sep
            else:
                current_build_path = os.path.join(current_build_path, part)

            btn = DraggableButton(f" {part} ", current_build_path)
            btn.setToolTip(f"点击跳转: {current_build_path}")
            btn.setStatusTip(f"跳转到: {current_build_path}")
            btn.setStyleSheet(f"""
                QPushButton {{ 
                    border: none; 
                    background: transparent; 
                    color: {text_color}; 
                    padding: 6px 12px; 
                    border-radius: 4px; 
                    font-weight: bold; 
                    font-family: 'Segoe UI', Arial; 
                    font-size: 11pt; 
                }}
                QPushButton:hover {{ background: {hover_bg}; }}
            """)
            btn.clicked.connect(lambda checked, p=current_build_path: self.path_clicked.emit(p))
            self.layout.addWidget(btn)

            if i < len(parts) - 1:
                sep = QLabel(" > ")
                sep.setStyleSheet(f"color: #888; font-weight: bold; font-size: 11pt; margin: 0 4px;")
                self.layout.addWidget(sep)

        self.layout.addStretch()


# --- 主界面 ---
class DiskAnalyzerApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DiskAnalyzer")
        self.resize(1600, 1000)

        self.current_theme = "system"
        self.current_path = ""
        self.total_size = 0
        self.scan_data = []
        self.worker = None
        self.history = []
        self.history_index = -1
        self.ignore_sync = False

        self.init_ui()
        self.apply_theme("system")
        self.load_drives()

        # 检查管理员权限并提示
        if not is_admin():
            QMessageBox.warning(self, "权限提示", "当前未以管理员身份运行。\n某些系统目录可能无法扫描。")

    def init_ui(self):
        self.create_toolbar()

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QHBoxLayout(main_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)

        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setHandleWidth(3)

        # ================= 左侧面板 =================
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)

        left_tools = QFrame()
        left_tools.setStyleSheet("border-bottom: 1px solid #ddd;")
        left_tools.setFixedHeight(45)
        lt_layout = QHBoxLayout(left_tools)
        lt_layout.setContentsMargins(5, 0, 5, 0)
        lt_layout.setSpacing(8)

        btn_home = QPushButton("🏠")
        btn_home.setToolTip("显示所有驱动器")
        btn_home.setStatusTip("返回根节点显示所有驱动器")
        btn_home.setFixedSize(32, 32)
        btn_home.clicked.connect(self.reset_tree_root)

        btn_locate = QPushButton("🎯")
        btn_locate.setToolTip("定位当前右侧文件夹")
        btn_locate.setStatusTip("在文件树中定位当前显示的文件夹")
        btn_locate.setFixedSize(32, 32)
        btn_locate.clicked.connect(self.locate_in_tree)

        btn_collapse = QPushButton("➖")
        btn_collapse.setToolTip("折叠所有")
        btn_collapse.setFixedSize(32, 32)
        btn_collapse.clicked.connect(lambda: self.sys_tree.collapseAll())

        lt_layout.addWidget(btn_home)
        lt_layout.addWidget(btn_locate)
        lt_layout.addWidget(btn_collapse)
        lt_layout.addStretch()

        left_layout.addWidget(left_tools)

        self.left_v_splitter = QSplitter(Qt.Vertical)

        # 1. 系统文件树
        self.file_system_model = QFileSystemModel()
        self.file_system_model.setRootPath(QDir.rootPath())
        self.file_system_model.setFilter(QDir.NoDotAndDotDot | QDir.AllDirs | QDir.Drives)

        self.sys_tree = QTreeView()
        self.sys_tree.setModel(self.file_system_model)
        for i in range(1, 4): self.sys_tree.setColumnHidden(i, True)
        self.sys_tree.setHeaderHidden(True)
        self.sys_tree.clicked.connect(self.on_sys_tree_clicked)
        self.left_v_splitter.addWidget(self.sys_tree)

        # 2. 驱动器列表
        drive_box = QWidget()
        d_layout = QVBoxLayout(drive_box)
        d_layout.setContentsMargins(0, 0, 0, 0)
        d_layout.setSpacing(0)

        drive_header = QLabel("  本地驱动器")
        drive_header.setFixedHeight(35)
        drive_header.setObjectName("SubHeader")
        drive_header.setStyleSheet("font-weight: bold; font-size: 11pt;")
        d_layout.addWidget(drive_header)

        self.drive_list = QTableWidget()
        self.drive_list.setColumnCount(2)
        self.drive_list.setHorizontalHeaderLabels(["名称", "使用情况"])
        self.drive_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.drive_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.drive_list.verticalHeader().setVisible(False)
        self.drive_list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.drive_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.drive_list.setShowGrid(False)
        self.drive_list.cellClicked.connect(self.on_drive_clicked)

        d_layout.addWidget(self.drive_list)
        self.left_v_splitter.addWidget(drive_box)
        self.left_v_splitter.setSizes([700, 250])

        left_layout.addWidget(self.left_v_splitter)
        self.main_splitter.addWidget(left_panel)

        # ================= 右侧面板 =================
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.content_tabs = QTabWidget()
        self.content_tabs.setObjectName("ContentTabs")

        # --- Tab 1: 详情列表 ---
        list_tab = QWidget()
        list_l = QVBoxLayout(list_tab)
        list_l.setContentsMargins(0, 0, 0, 0)
        list_l.setSpacing(0)

        addr_frame = QFrame()
        addr_frame.setFixedHeight(60)
        addr_frame.setObjectName("AddressBar")
        addr_l = QHBoxLayout(addr_frame)
        addr_l.setContentsMargins(10, 10, 10, 10)
        addr_l.setSpacing(8)

        self.btn_back = QPushButton("←")
        self.btn_back.setFixedSize(38, 38)
        self.btn_back.setToolTip("后退")
        self.btn_back.clicked.connect(self.go_back)
        self.btn_back.setEnabled(False)

        self.btn_forward = QPushButton("→")
        self.btn_forward.setFixedSize(38, 38)
        self.btn_forward.setToolTip("前进")
        self.btn_forward.clicked.connect(self.go_forward)
        self.btn_forward.setEnabled(False)

        self.btn_up_level = QPushButton("↑")
        self.btn_up_level.setFixedSize(38, 38)
        self.btn_up_level.setToolTip("上一级")
        self.btn_up_level.clicked.connect(self.go_up_directory)
        self.btn_up_level.setEnabled(False)

        addr_l.addWidget(self.btn_back)
        addr_l.addWidget(self.btn_forward)
        addr_l.addWidget(self.btn_up_level)

        self.breadcrumb_bar = BreadcrumbBar()
        self.breadcrumb_bar.path_clicked.connect(lambda p: self.start_scan(p, push_history=True))

        scroll_area = QScrollArea()
        scroll_area.setWidget(self.breadcrumb_bar)
        scroll_area.setWidgetResizable(True)
        scroll_area.setFixedHeight(45)
        scroll_area.setFrameShape(QFrame.NoFrame)
        scroll_area.setStyleSheet("background: transparent;")
        addr_l.addWidget(scroll_area)

        list_l.addWidget(addr_frame)

        self.scan_progress = QProgressBar()
        self.scan_progress.setFixedHeight(4)
        self.scan_progress.setTextVisible(False)
        self.scan_progress.setStyleSheet(
            "QProgressBar {border: none; background: transparent;} QProgressBar::chunk {background: #0078d4;}")
        self.scan_progress.hide()
        list_l.addWidget(self.scan_progress)

        self.stats_header = QFrame()
        self.stats_header.setFixedHeight(40)
        self.stats_header.setObjectName("StatsHeader")
        head_l = QHBoxLayout(self.stats_header)
        head_l.setContentsMargins(15, 0, 15, 0)
        self.lbl_header_stats = QLabel("准备就绪")
        self.lbl_header_stats.setStyleSheet("font-size: 11pt;")
        head_l.addWidget(self.lbl_header_stats)
        list_l.addWidget(self.stats_header)

        self.tree = QTreeWidget()
        self.tree.setSortingEnabled(True)
        headers = ["名称", "占比条", "占比", "大小", "文件数", "文件夹数", "修改时间", "类型"]
        self.tree.setHeaderLabels(headers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setObjectName("DetailTree")
        self.tree.itemDoubleClicked.connect(self.on_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.open_context_menu)
        self.tree.setIconSize(QSize(22, 22))

        widths = [350, 120, 80, 100, 80, 80, 160, 90]
        for i, w in enumerate(widths):
            self.tree.setColumnWidth(i, w)

        list_l.addWidget(self.tree)
        self.content_tabs.addTab(list_tab, " 详情列表 ")

        # --- Tab 2: 图表 ---
        chart_tab = QWidget()
        chart_cl = QVBoxLayout(chart_tab)
        chart_ctrl = QHBoxLayout()
        chart_ctrl.addWidget(QLabel("视图模式:"))
        self.combo_chart = QComboBox()
        self.combo_chart.addItems(["甜甜圈图", "矩形树图"])
        self.combo_chart.currentIndexChanged.connect(self.switch_chart_view)
        chart_ctrl.addWidget(self.combo_chart)
        chart_ctrl.addStretch()
        self.chart = DiskUsageChart(self)
        chart_cl.addLayout(chart_ctrl)
        chart_cl.addWidget(self.chart)
        self.content_tabs.addTab(chart_tab, " 图表分析 ")

        # --- Tab 3: 统计 ---
        stats_tab = QWidget()
        stats_sl = QVBoxLayout(stats_tab)
        self.stats_table = QTableWidget()
        self.stats_table.setColumnCount(4)
        self.stats_table.setHorizontalHeaderLabels(["扩展名", "总大小", "数量", "占比"])
        self.stats_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.stats_table.setSortingEnabled(True)
        self.stats_table.setObjectName("StatsTable")
        stats_sl.addWidget(self.stats_table)
        self.content_tabs.addTab(stats_tab, " 类型统计 ")

        right_layout.addWidget(self.content_tabs)

        self.main_splitter.addWidget(right_panel)
        self.main_splitter.setSizes([450, 1150])

        main_layout.addWidget(self.main_splitter)

        self.statusBar().showMessage("准备就绪")

    def create_toolbar(self):
        toolbar = QToolBar("Main Toolbar")
        toolbar.setIconSize(QSize(40, 40))
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.addToolBar(Qt.TopToolBarArea, toolbar)

        def add_btn(text, slot, tip):
            act = QAction(text, self)
            act.setToolTip(tip)
            act.setStatusTip(tip)
            act.triggered.connect(slot)
            font = QFont("Segoe UI", 11)
            font.setBold(True)
            act.setFont(font)
            toolbar.addAction(act)
            return act

        add_btn("📁 选择文件夹", self.select_folder, "打开选择对话框分析指定文件夹")
        toolbar.addSeparator()
        add_btn("🔄 刷新数据", lambda: self.start_scan(self.current_path, push_history=False), "重新扫描当前目录")
        add_btn("⏹ 停止扫描", self.stop_scan, "停止当前的扫描任务")
        toolbar.addSeparator()
        add_btn("📂 资源管理器", lambda: self.open_in_explorer(self.current_path), "在Windows资源管理器中打开当前位置")
        add_btn("🗑 删除选中", self.delete_selected_item, "永久删除选中的文件或文件夹")

        empty = QWidget()
        empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar.addWidget(empty)

        btn_settings = QToolButton()
        btn_settings.setText("⚙ 设置")
        btn_settings.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn_settings.setPopupMode(QToolButton.InstantPopup)
        btn_settings.setStatusTip("更改应用主题颜色及权限管理")
        font = QFont("Segoe UI", 11);
        font.setBold(True)
        btn_settings.setFont(font)

        menu_settings = QMenu()

        # 主题
        menu_settings.addSection("外观")
        ag = QActionGroup(self)
        for name, mode in [("☀ 浅色模式", "light"), ("🌙 深色模式", "dark"), ("💻 跟随系统", "system")]:
            a = menu_settings.addAction(name)
            a.setCheckable(True)
            if mode == "system": a.setChecked(True)
            a.triggered.connect(lambda c, m=mode: self.apply_theme(m))
            ag.addAction(a)

        # 权限
        menu_settings.addSeparator()
        menu_settings.addSection("高级权限")

        act_admin = menu_settings.addAction("🛡 获取管理员权限")
        act_admin.triggered.connect(self.restart_as_admin)

        act_perm = menu_settings.addAction("🔧 永久管理员")
        act_perm.triggered.connect(self.set_permanent_admin)

        btn_settings.setMenu(menu_settings)
        toolbar.addWidget(btn_settings)

    # --- 提权功能 ---
    def restart_as_admin(self):
        if is_admin():
            QMessageBox.information(self, "提示", "当前已经是管理员权限。")
            return

        if getattr(sys, 'frozen', False):
            executable = sys.executable
            params = ""
        else:
            executable = sys.executable
            params = f'"{sys.argv[0]}"'

        try:
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
            if ret > 32:
                sys.exit()
            else:
                QMessageBox.warning(self, "错误", "提升权限失败或被取消。")
        except Exception as e:
            QMessageBox.warning(self, "错误", f"无法重启: {e}")

    def set_permanent_admin(self):
        if not getattr(sys, 'frozen', False):
            reply = QMessageBox.question(self, "警告",
                                         "当前运行在脚本模式。\n设置永久管理员会影响所有 Python 脚本。\n是否继续？",
                                         QMessageBox.Yes | QMessageBox.No)
            if reply != QMessageBox.Yes: return
            target = sys.executable
        else:
            target = sys.executable

        try:
            key_path = r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_WRITE)
            except FileNotFoundError:
                key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path)

            winreg.SetValueEx(key, target, 0, winreg.REG_SZ, "~ RUNASADMIN")
            winreg.CloseKey(key)
            QMessageBox.information(self, "成功", f"已设置永久管理员权限。\n目标: {target}\n下次启动生效。")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"注册表写入失败: {e}")

    def apply_theme(self, mode):
        self.current_theme = mode
        app = QApplication.instance()
        app.setStyle(QStyleFactory.create("Fusion"))
        use_dark = (mode == "dark")

        base_qss = """
            QToolBar { padding: 12px; spacing: 15px; border-bottom: 1px solid #ccc; }
            QToolButton { font-weight: bold; border-radius: 4px; padding: 5px; }
            QHeaderView::section { padding: 10px; font-weight: bold; border: none; border-bottom: 2px solid #ccc; font-size: 11pt; }
            QTableCornerButton::section { border: none; background-color: transparent; }
            QTreeWidget::item { padding: 6px; font-size: 10pt; }
            QTableWidget::item { padding: 6px; font-size: 10pt; }
            QTabWidget::pane { border: 1px solid #ccc; top: -1px; } 
            QTabBar::tab { padding: 10px 25px; font-weight: bold; font-size: 11pt; border-top-left-radius: 4px; border-top-right-radius: 4px; margin-right: 2px; }
            QToolTip { color: #ffffff; background-color: #333333; border: 1px solid #ffffff; }
        """

        if use_dark:
            palette = QPalette()
            palette.setColor(QPalette.Window, QColor(53, 53, 53))
            palette.setColor(QPalette.WindowText, Qt.white)
            palette.setColor(QPalette.Base, QColor(35, 35, 35))
            palette.setColor(QPalette.AlternateBase, QColor(53, 53, 53))
            palette.setColor(QPalette.ToolTipBase, Qt.white)
            palette.setColor(QPalette.ToolTipText, Qt.white)
            palette.setColor(QPalette.Text, Qt.white)
            palette.setColor(QPalette.Button, QColor(53, 53, 53))
            palette.setColor(QPalette.ButtonText, Qt.white)
            palette.setColor(QPalette.BrightText, Qt.red)
            palette.setColor(QPalette.Link, QColor(42, 130, 218))
            palette.setColor(QPalette.Highlight, QColor(42, 130, 218))
            palette.setColor(QPalette.HighlightedText, Qt.black)
            app.setPalette(palette)

            dark_qss = base_qss + """
                QToolBar { background-color: #333; border-bottom: 1px solid #555; }
                QToolButton:hover { background-color: #505050; }
                QHeaderView::section { background-color: #383838; color: #ddd; border-bottom: 2px solid #555; }
                QTableCornerButton::section { background-color: #383838; }
                QTreeWidget, QTableWidget, QTreeView { background-color: #2b2b2b; color: #eee; border: 1px solid #555; alternate-background-color: #323232; }
                QTreeWidget::item:selected { background-color: #3a96dd; color: white; }
                QLabel { color: #eee; }
                QFrame#AddressBar, QFrame#StatsHeader { background-color: #383838; border-bottom: 1px solid #555; }
                QTabBar::tab { background: #444; color: #aaa; border: 1px solid #555; border-bottom: none; }
                QTabBar::tab:selected { background: #2b2b2b; color: white; border-top: 3px solid #3a96dd; }
                QLineEdit { background-color: #2b2b2b; color: #eee; border: 1px solid #555; }
                QPushButton { color: #eee; }
                QScrollBar:vertical { border: none; background: #2b2b2b; width: 12px; margin: 0; }
                QScrollBar::handle:vertical { background: #555; min-height: 20px; border-radius: 6px; }
                QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
            """
            self.setStyleSheet(dark_qss)
            self.lbl_header_stats.setStyleSheet("font-size: 11pt; color: #ccc;")
        else:
            app.setPalette(app.style().standardPalette())
            light_qss = base_qss + """
                QToolBar { background-color: #f8f9fa; }
                QToolButton:hover { background-color: #e2e6ea; }
                QHeaderView::section { background-color: #f1f3f5; color: #495057; border-bottom: 2px solid #dee2e6; }
                QTableCornerButton::section { background-color: #f1f3f5; }
                QTreeWidget, QTableWidget, QTreeView { background-color: white; color: #212529; border: 1px solid #dee2e6; alternate-background-color: #f8f9fa; }
                QTreeWidget::item:selected { background-color: #0078d4; color: white; }
                QFrame#AddressBar, QFrame#StatsHeader { background-color: #f8f9fa; border-bottom: 1px solid #dee2e6; }
                QTabBar::tab { background: #e9ecef; color: #495057; border: 1px solid #ced4da; border-bottom: none; }
                QTabBar::tab:selected { background: white; color: #0078d4; border-top: 3px solid #0078d4; }
                QLineEdit { background-color: white; border: 1px solid #ced4da; }
            """
            self.setStyleSheet(light_qss)
            self.lbl_header_stats.setStyleSheet("font-size: 11pt; color: #555;")

        self.chart.set_theme(use_dark)
        self.breadcrumb_bar.set_path(self.current_path, use_dark)

        for row in range(self.drive_list.rowCount()):
            widget = self.drive_list.cellWidget(row, 1)
            if isinstance(widget, DriveUsageWidget):
                widget.set_dark_mode(use_dark)

    def load_drives(self):
        self.drive_list.setRowCount(0)
        volumes = QStorageInfo.mountedVolumes()
        is_dark = (self.current_theme == "dark")
        for vol in volumes:
            if vol.isValid() and vol.isReady():
                row = self.drive_list.rowCount()
                self.drive_list.insertRow(row)
                name = vol.rootPath()
                if vol.name(): name += f" ({vol.name()})"
                item_name = QTableWidgetItem(name)
                item_name.setData(Qt.UserRole, vol.rootPath())
                self.drive_list.setItem(row, 0, item_name)

                total = vol.bytesTotal()
                free = vol.bytesFree()
                percent = ((total - free) / total * 100) if total > 0 else 0
                usage_widget = DriveUsageWidget(percent, free, total, is_dark=is_dark)
                self.drive_list.setCellWidget(row, 1, usage_widget)
        self.drive_list.verticalHeader().setDefaultSectionSize(55)

    def reset_tree_root(self):
        self.sys_tree.setRootIndex(self.file_system_model.index(""))
        self.sys_tree.collapseAll()

    def sync_left_tree(self, path):
        if not path: return
        self.ignore_sync = True

        idx = self.file_system_model.index(path)

        if idx.isValid():
            root_idx = self.file_system_model.index("")
            if self.sys_tree.rootIndex() != root_idx:
                self.sys_tree.setRootIndex(root_idx)

            # 展开父级
            current = idx
            while current.isValid() and current != root_idx:
                self.sys_tree.expand(current)
                current = current.parent()

            self.sys_tree.setCurrentIndex(idx)
            self.sys_tree.scrollTo(idx, QAbstractItemView.PositionAtCenter)

        self.ignore_sync = False

    def locate_in_tree(self):
        item = self.tree.currentItem()
        target_path = self.current_path
        if item:
            sub_path = item.data(0, Qt.UserRole + 1)
            if sub_path and os.path.isdir(sub_path):
                target_path = sub_path

        self.sync_left_tree(target_path)
        self.statusBar().showMessage(f"已定位: {target_path}")

    def on_sys_tree_clicked(self, index):
        if self.ignore_sync: return
        path = self.file_system_model.filePath(index)
        if os.path.isdir(path):
            self.start_scan(path, push_history=True, sync_left=False)

    def on_drive_clicked(self, row, col):
        path = self.drive_list.item(row, 0).data(Qt.UserRole)
        self.start_scan(path, push_history=True, sync_left=True)

    def select_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder: self.start_scan(folder, push_history=True, sync_left=True)

    def stop_scan(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait()
            self.lbl_header_stats.setText("已停止")
            self.scan_progress.hide()
            self.statusBar().showMessage("扫描已停止")

    def start_scan(self, path, push_history=True, sync_left=False):
        if not path or not os.path.exists(path): return
        path = os.path.normpath(path)

        if push_history and path != self.current_path:
            if self.history_index < len(self.history) - 1:
                self.history = self.history[:self.history_index + 1]
            self.history.append(path)
            self.history_index = len(self.history) - 1
            self.update_nav_buttons()

        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait()

        self.current_path = path
        is_dark = (self.current_theme == "dark")
        self.breadcrumb_bar.set_path(path, is_dark)

        if sync_left:
            self.sync_left_tree(path)

        self.tree.clear()
        self.stats_table.setRowCount(0)
        self.lbl_header_stats.setText(f"正在扫描: {path} ...")
        self.statusBar().showMessage(f"正在分析 {path} ...")

        self.scan_progress.show()
        self.scan_progress.setRange(0, 0)  # 忙碌动画

        self.chart.ax.clear()
        self.chart.ax.text(0.5, 0.5, "分析中...", ha='center', va='center', color=self.chart.text_color)
        self.chart.draw()

        self.content_tabs.setCurrentIndex(0)

        self.worker = ScannerWorker(path)
        self.worker.finished_signal.connect(self.on_scan_finished)
        self.worker.error_signal.connect(self.on_error)
        self.worker.start()

    def on_scan_finished(self, data, total_size, total_files, total_folders, ext_stats):
        self.scan_progress.hide()
        self.statusBar().showMessage("扫描完成")
        self.total_size = total_size
        self.scan_data = data

        header_text = f"目录: {os.path.basename(self.current_path) or self.current_path}  |  大小: {format_bytes(total_size)}  |  文件: {total_files}  |  文件夹: {total_folders}"
        self.lbl_header_stats.setText(header_text)

        self.populate_tree(data)
        self.update_stats_table(ext_stats, total_size)

        mode = "pie" if self.combo_chart.currentIndex() == 0 else "tree"
        self.chart.update_chart(data, total_size, mode)

    def populate_tree(self, data):
        self.tree.setSortingEnabled(False)
        for item in data:
            tree_item = SortableTreeWidgetItem(self.tree)
            tree_item.setText(0, item['name'])
            tree_item.setData(0, Qt.UserRole, item['name'])
            tree_item.setData(0, Qt.UserRole + 1, item['path'])
            tree_item.setData(0, Qt.UserRole + 2, item['type'])

            icon = QStyle.SP_DirIcon if item['type'] == 'folder' else QStyle.SP_FileIcon
            tree_item.setIcon(0, self.style().standardIcon(icon))

            percent = (item['size'] / self.total_size * 100) if self.total_size > 0 else 0
            tree_item.setText(2, f"{percent:.1f}%")
            tree_item.setData(2, Qt.UserRole, percent)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(percent))
            bar.setStyleSheet(f"""
                QProgressBar {{ background: transparent; border: none; height: 16px; }} 
                QProgressBar::chunk {{ background: #5c9aff; border-radius: 2px; }}
            """)
            self.tree.setItemWidget(tree_item, 1, bar)

            tree_item.setText(3, format_bytes(item['size']))
            tree_item.setData(3, Qt.UserRole, item['size'])
            tree_item.setText(4, str(item['file_count']))
            tree_item.setData(4, Qt.UserRole, item['file_count'])
            tree_item.setText(5, str(item['folder_count']))
            tree_item.setData(5, Qt.UserRole, item['folder_count'])
            tree_item.setText(6, format_time(item['mtime']))
            tree_item.setData(6, Qt.UserRole, item['mtime'])
            tree_item.setText(7, "文件夹" if item['type'] == 'folder' else os.path.splitext(item['name'])[1])

        self.tree.setSortingEnabled(True)
        self.tree.sortItems(3, Qt.DescendingOrder)

    def update_stats_table(self, stats, total_size):
        self.stats_table.setSortingEnabled(False)
        self.stats_table.setRowCount(0)
        sorted_stats = sorted(stats.items(), key=lambda x: x[1]['size'], reverse=True)
        self.stats_table.setRowCount(len(sorted_stats))
        for row, (ext, info) in enumerate(sorted_stats):
            size = info['size']
            count = info['count']
            percent = (size / total_size * 100) if total_size > 0 else 0
            self.stats_table.setItem(row, 0, QTableWidgetItem(ext))
            item_size = QTableWidgetItem(format_bytes(size))
            item_size.setData(Qt.UserRole, size)
            self.stats_table.setItem(row, 1, item_size)
            item_count = QTableWidgetItem(str(count))
            item_count.setData(Qt.UserRole, count)
            self.stats_table.setItem(row, 2, item_count)
            bar_w = QWidget()
            l = QHBoxLayout(bar_w)
            l.setContentsMargins(5, 2, 5, 2)
            pb = QProgressBar()
            pb.setValue(int(percent))
            pb.setFormat(f"{percent:.1f}%")
            pb.setStyleSheet(
                "QProgressBar { background: transparent; border: none; text-align: center; } QProgressBar::chunk { background: #87cefa; border-radius: 2px; }")
            l.addWidget(pb)
            self.stats_table.setCellWidget(row, 3, bar_w)
        self.stats_table.setSortingEnabled(True)

    def switch_chart_view(self, idx):
        if not self.scan_data: return
        mode = "pie" if idx == 0 else "tree"
        self.chart.update_chart(self.scan_data, self.total_size, mode)

    def on_item_double_clicked(self, item, col):
        path = item.data(0, Qt.UserRole + 1)
        type_ = item.data(0, Qt.UserRole + 2)
        if type_ == 'folder':
            self.start_scan(path, push_history=True, sync_left=False)
        else:
            self.open_in_explorer(path)

    def go_back(self):
        if self.history_index > 0:
            self.history_index -= 1
            path = self.history[self.history_index]
            self.start_scan(path, push_history=False, sync_left=True)
            self.update_nav_buttons()

    def go_forward(self):
        if self.history_index < len(self.history) - 1:
            self.history_index += 1
            path = self.history[self.history_index]
            self.start_scan(path, push_history=False, sync_left=True)
            self.update_nav_buttons()

    def go_up_directory(self):
        parent = os.path.dirname(self.current_path)
        if parent and parent != self.current_path:
            self.start_scan(parent, push_history=True, sync_left=True)

    def update_nav_buttons(self):
        self.btn_back.setEnabled(self.history_index > 0)
        self.btn_forward.setEnabled(self.history_index < len(self.history) - 1)
        parent = os.path.dirname(self.current_path)
        self.btn_up_level.setEnabled(bool(parent and parent != self.current_path))

    def open_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item: return
        path = item.data(0, Qt.UserRole + 1)
        menu = QMenu()
        act_open = menu.addAction("打开")
        act_explore = menu.addAction("在资源管理器中打开")
        menu.addSeparator()
        act_del = menu.addAction("删除")
        action = menu.exec_(self.tree.viewport().mapToGlobal(pos))
        if action == act_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif action == act_explore:
            self.open_in_explorer(path)
        elif action == act_del:
            self.delete_item(path)

    def open_in_explorer(self, path):
        if sys.platform == 'win32':
            os.system(f'explorer /select,"{os.path.normpath(path)}"')
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def delete_item(self, path):
        reply = QMessageBox.question(self, '确认删除', f"永久删除?\n{path}", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            try:
                if os.path.isfile(path):
                    os.remove(path)
                else:
                    shutil.rmtree(path)
                self.start_scan(self.current_path, push_history=False)
            except Exception as e:
                QMessageBox.critical(self, "Error", str(e))

    def delete_selected_item(self):
        item = self.tree.currentItem()
        if item:
            path = item.data(0, Qt.UserRole + 1)
            self.delete_item(path)

    def on_error(self, msg):
        self.scan_progress.hide()
        self.statusBar().showMessage(f"错误: {msg}")
        QMessageBox.warning(self, "Error", msg)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DiskAnalyzerApp()
    window.show()
    sys.exit(app.exec_())