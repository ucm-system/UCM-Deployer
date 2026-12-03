# -*- coding: utf-8 -*-
"""GUI 冒烟测试（offscreen 模式，无显示器环境可跑）。

覆盖：三步导航守卫、服务器单选、镜像下拉筛选、安装包下载链接、
whl 选择即时反馈、docker run 命令生成（NPU/GPU 模板）、界面无黑块。
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")


def _automate_message_boxes() -> None:
    """offscreen 下模态对话框会永久阻塞，自动应答。"""
    from PySide6.QtWidgets import QMessageBox

    for name in ("information", "warning", "critical", "about"):
        setattr(QMessageBox, name,
                staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes)
    QMessageBox.exec = lambda self, *a, **k: QMessageBox.StandardButton.Ok  # noqa: A001


_automate_message_boxes()

# 不可达地址使用 127.0.0.1:1（连接立即被拒），避免测试遗留连接超时线程
UNREACHABLE_HOST, UNREACHABLE_PORT = "127.0.0.1", 1


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _shutdown_tasks_after_test(qapp):
    """每个测试结束后等待/关闭所有后台任务线程，防止运行中线程被回收。"""
    yield
    from PySide6.QtWidgets import QApplication

    from ucm_deployer.gui.widgets.common import ParallelTaskPanel, _task_threads
    for w in QApplication.topLevelWidgets():
        for panel in w.findChildren(ParallelTaskPanel):
            panel.shutdown()
    for t in list(_task_threads):
        t.join(15.0)
    qapp.processEvents()


def _wait_panel(panel, qapp, timeout=60):
    import time

    deadline = time.time() + timeout
    while panel.is_running() and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.05)
    qapp.processEvents()
    return not panel.is_running()


# ============================================================ 主窗口
def test_main_window_pages(qapp):
    from ucm_deployer.gui.main_window import MainWindow

    win = MainWindow()
    win.show()
    qapp.processEvents()
    for i in range(4):
        win.goto_step(i)
        qapp.processEvents()
    # 自由跳转：无前置校验，页面跟随到最后一步
    assert win.pages.currentIndex() == 3
    win.close()


def test_nav_is_flat_buttons(qapp):
    from ucm_deployer.gui.main_window import MainWindow

    win = MainWindow()
    qapp.processEvents()
    assert len(win._nav_buttons) == 6
    assert win.nav_group.exclusive()
    for i, btn in enumerate(win._nav_buttons):
        assert btn.objectName() == "navBtn"
        # 「（可选）批量部署」位于步骤4 与步骤5 之间，无编号前缀
        if i == 4:
            expected = "（可选）批量部署"
        else:
            expected = f"步骤{i + 1 if i < 4 else i}："
        assert btn.text().startswith(expected)
        assert btn.isCheckable()
    assert win._nav_buttons[0].isChecked()
    win.goto_step(0)
    assert win._nav_buttons[0].isChecked()
    # 首步无「上一步」、末步无「下一步」；上/下一步按钮均不标蓝（无 accent）
    assert win._prev_btn.isHidden()
    assert not win._prev_btn.property("accent")
    assert not win._next_btn.property("accent")
    win.goto_step(3)
    qapp.processEvents()
    assert not win._prev_btn.isHidden() and not win._next_btn.isHidden()
    win.goto_step(5)
    qapp.processEvents()
    assert not win._prev_btn.isHidden()
    assert win._next_btn.isHidden()
    win.close()


def test_nav_free_jump(qapp, tmp_path):
    """自由跳转：无服务器/无镜像也可进入任意步骤（操作时才拦截）。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.gui.main_window import MainWindow

    s = ServerInfo.create(name="n", host=UNREACHABLE_HOST, port=UNREACHABLE_PORT)
    win = MainWindow()
    win.show()
    qapp.processEvents()

    # 无服务器 -> 步骤2/3 均可直接进入
    win.goto_step(2)
    qapp.processEvents()
    assert win.current_step() == 2
    assert win.pages.currentIndex() == 2
    win.goto_step(1)
    qapp.processEvents()
    assert win.current_step() == 1
    win.goto_step(0)
    qapp.processEvents()
    assert win.current_step() == 0

    # 有服务器无镜像 -> 步骤3 也可进入
    win.ctx.selected = [s]
    win.goto_step(2)
    qapp.processEvents()
    assert win.current_step() == 2
    win.close()


def test_container_page_intercepts_without_server(qapp, tmp_path):
    """操作时拦截：未登录服务器时创建容器/刷新镜像被拦截且状态不变。"""
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    page = ContainerPage(ctx)
    page.on_enter()
    qapp.processEvents()
    # 未登录：进入页面提示状态、下拉为占位
    assert "未登录服务器" in page.ucm_check_label.text()

    page._create()          # 弹提示（自动应答）后返回，不创建
    page._refresh_images()
    qapp.processEvents()
    assert ctx.containers == {}
    assert page._images == []


def test_container_page_fits_one_screen(qapp):
    """排版回归：步骤3 一屏可见（无滚动容器，关键区域获得合理布局尺寸）。"""
    from ucm_deployer.gui.main_window import MainWindow

    win = MainWindow()
    win.resize(1280, 860)
    win.show()
    qapp.processEvents()
    win.goto_step(2)
    qapp.processEvents()

    page = win.container_page
    # 布局最小需求须适配窗口可用高度（超出则内容被裁剪）
    available = win.centralWidget().height()
    assert page.minimumSizeHint().height() <= available, \
        f"步骤3 最小高度 {page.minimumSizeHint().height()}px 超过可用 {available}px"
    # 布局实际分配后：命令编辑框/挂载表格/任务面板均获得可用尺寸（未被压没）
    assert page.cmd_edit.height() >= 100, f"命令框被压缩: {page.cmd_edit.height()}px"
    assert page.mount_table.height() >= 60, f"统一挂载表被压缩: {page.mount_table.height()}px"
    assert page.panel.height() >= 100, f"任务面板被压缩: {page.panel.height()}px"
    win.close()


def test_status_bar_summary(qapp, tmp_path):
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.main_window import MainWindow

    win = MainWindow()
    win._update_status()
    assert "未登录" in win.statusBar().currentMessage()
    s = ServerInfo.create(name="srv1", host="10.0.0.1")
    win.ctx.selected = [s]
    win._update_status()
    assert "srv1" in win.statusBar().currentMessage()
    assert "未确定" in win.statusBar().currentMessage()
    win.ctx.images = {s.id: "img:t"}
    win._update_status()
    assert "已确定" in win.statusBar().currentMessage()
    win.close()


def test_main_window_no_black_areas(qapp):
    """回归测试：布局间隙不得出现未绘制黑色（QSS 规则顺序 bug 曾致窗口大片黑色）。"""
    from ucm_deployer.gui.main_window import MainWindow
    from ucm_deployer.gui.theme import apply_light_theme

    apply_light_theme(qapp)
    win = MainWindow()
    win.resize(1320, 880)
    win.show()
    qapp.processEvents()
    img = win.grab().toImage()

    points = [
        (6, 6, "窗口左上边距"),
        (660, 6, "窗口顶边距"),
        (30, 440, "导航下方留白"),
        (660, 874, "窗口底边距"),
        (1314, 440, "窗口右边距"),
    ]
    blacks = []
    for x, y, label in points:
        c = img.pixelColor(x, y)
        hexs = f"#{c.red():02x}{c.green():02x}{c.blue():02x}"
        if c.lightness() < 100:
            blacks.append(f"{label}({x},{y})={hexs}")
    assert not blacks, "存在未绘制黑色区域: " + ", ".join(blacks)

    c = img.pixelColor(30, 440)
    assert c.red() > 230 and c.green() > 230 and c.blue() > 230, \
        f"留白区非浅色: #{c.red():02x}{c.green():02x}{c.blue():02x}"
    win.close()


# ============================================================ 步骤1：服务器单选
def test_server_page_single_selection(qapp, tmp_path):
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.server_page import ServerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.registry.upsert(_mk_server(ctx, "node1", "10.0.0.1"))
    ctx.registry.upsert(_mk_server(ctx, "node2", "10.0.0.2"))
    page = ServerPage(ctx)
    # 回归：构造后（打开程序）即显示历史服务器，无需先添加一条
    assert page.table.rowCount() == 2

    # 点选第一行 = 选定当前操作服务器
    page.table.selectRow(0)
    qapp.processEvents()
    assert len(ctx.selected) == 1
    assert ctx.selected[0].name == "node1"

    # 再点选第二行 -> 单选自动切换
    page.table.selectRow(1)
    qapp.processEvents()
    assert len(ctx.selected) == 1
    assert ctx.selected[0].name == "node2"
    assert ctx.server.name == "node2"


def test_server_page_actions_target_selected(qapp, tmp_path):
    """回归：编辑/删除作用于点选的服务器行（经 userData 寻址，与行序解耦）。"""
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.server_page import ServerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    s1 = _mk_server(ctx, "node1", "10.0.0.1")
    _mk_server(ctx, "node2", "10.0.0.2")
    page = ServerPage(ctx)

    # 未点选时：操作对象为 None（各操作弹提示，不误用旧行）
    assert page._current_server() is None

    # 点选 node1 后：操作对象是 node1
    page.table.selectRow(0)
    qapp.processEvents()
    assert page._current_server().id == s1.id

    # 删除作用于点选的 node1
    page._delete()
    qapp.processEvents()
    names = [s.name for s in ctx.registry.list_servers()]
    assert names == ["node2"], "删除应作用于点选的服务器"
    assert ctx.selected == []


def test_server_page_add_auto_checks(qapp, tmp_path):
    """回归：添加服务器后自动勾选登录。"""
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.server_page import ServerEditDialog, ServerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    page = ServerPage(ctx)

    orig_exec = ServerEditDialog.exec
    ServerEditDialog.exec = lambda self, *a, **k: ServerEditDialog.Accepted
    try:
        page._add()
    finally:
        ServerEditDialog.exec = orig_exec
    qapp.processEvents()
    assert page.table.rowCount() == 1
    assert len(ctx.selected) == 1, "新增后应自动勾选登录"
    assert ctx.server is not None


def _mk_server(ctx, name, host):
    from ucm_deployer.core.models import ServerInfo

    info = ServerInfo.create(name=name, host=host, password="pw")
    ctx.registry.upsert(info)
    return info


# ============================================================ 易用性：镜像筛选 + 下载链接
def test_image_combo_filter(qapp):
    """镜像下拉筛选：输入关键字提交后选中首个匹配项；未匹配回退当前选择。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox

    from ucm_deployer.core.models import DockerImage
    from ucm_deployer.gui.widgets.common import (combo_ref, fill_image_combo,
                                                 setup_image_combo)

    combo = QComboBox()
    setup_image_combo(combo)
    fill_image_combo(combo, [
        DockerImage("quay.io/ascend/vllm-ascend", "v0.23.0-a3", "id1", "18.2GB"),
        DockerImage("ucm-vllm", "v0.1", "id2", "5GB"),
        DockerImage("nginx", "latest", "id3", "100MB"),
    ])
    # 可编辑筛选 + 弹层限高 + 补全器包含匹配（不区分大小写）
    assert combo.isEditable() and combo.maxVisibleItems() == 10
    assert combo.insertPolicy() == QComboBox.InsertPolicy.NoInsert
    assert combo.completer() is not None
    assert combo.completer().filterMode() == Qt.MatchContains

    # 输入关键字结束编辑 -> 选中首个包含关键字的镜像
    combo.lineEdit().setText("nginx")
    combo.lineEdit().editingFinished.emit()
    assert combo_ref(combo) == "nginx:latest"

    # 输入未匹配文本 -> 回退为当前选择（不可自由输入）
    combo.lineEdit().setText("no-such-image")
    combo.lineEdit().editingFinished.emit()
    assert combo_ref(combo) == "nginx:latest"
    assert combo.currentText().startswith("nginx:latest")

    # 补全弹层选中项 -> 同步当前选择
    combo.completer().activated.emit(combo.itemText(0))
    assert combo_ref(combo) == "ucm-vllm:v0.1"


def test_theme_popup_contrast_rules(qapp):
    """回归：下拉弹层/补全列表必须有显式浅色样式（默认黑底黑字不可读）。"""
    from ucm_deployer.gui.theme import QSS

    assert "QComboBox QAbstractItemView" in QSS
    assert "#ffffff" in QSS.split("QComboBox QAbstractItemView")[1].split("}")[0]
    assert "QListView#imageFilterPopup" in QSS
    assert "#ffffff" in QSS.split("QListView#imageFilterPopup")[1].split("}")[0]


def test_fill_image_combo_ordering_and_placeholder(qapp):
    from PySide6.QtWidgets import QComboBox

    from ucm_deployer.core.models import DockerImage
    from ucm_deployer.gui.widgets.common import combo_ref, fill_image_combo

    combo = QComboBox()
    images = [
        DockerImage("quay.io/ascend/vllm-ascend", "v0.23.0-a3", "id1", "18.2GB"),
        DockerImage("ucm-vllm", "v0.1", "id2", "5GB"),
    ]
    fill_image_combo(combo, images,
                     current="quay.io/ascend/vllm-ascend:v0.23.0-a3")
    assert combo.count() == 2
    assert combo_ref(combo) == "quay.io/ascend/vllm-ascend:v0.23.0-a3"
    assert "18.2GB" in combo.currentText(), "应显示镜像大小"
    assert "ucm-vllm:v0.1" in combo.itemText(0), "疑似 UCM 镜像应排在最前"

    fill_image_combo(combo, [])
    assert combo_ref(combo) == ""
    assert "尚未加载" in combo.currentText()


def test_image_page_download_hints(qapp, tmp_path):
    """步骤2 包输入框下方应提供在线下载链接提示（本地无包时指引获取）。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.selected = [ServerInfo.create(name="n1", host=UNREACHABLE_HOST,
                                      port=UNREACHABLE_PORT)]
    page = ImagePage(ctx)
    # UCM whl 下载指引：GitHub Releases 链接可点击
    assert "unified-cache-management/releases" in page.ucm_dl_hint.text()
    assert page.ucm_dl_hint.openExternalLinks()
    assert "github.com" in page.ucm_dl_hint.toolTip()
    # wrapt 下载指引：PyPI 1.17.2 链接 + 架构匹配提示
    assert "pypi.org/project/wrapt/1.17.2" in page.wrapt_dl_hint.text()
    assert page.wrapt_dl_hint.openExternalLinks()
    assert "Python 版本" in page.wrapt_dl_hint.text()
    assert "manylinux/glibc" in page.wrapt_dl_hint.text()
    # ucm-toolkit 下载指引：与 UCM 同站点（GitHub Releases）
    assert "unified-cache-management/releases" in page.toolkit_dl_hint.text()
    assert page.toolkit_dl_hint.openExternalLinks()
    # 镜像仓库拉取入口与“可跳过构建”的流程提示
    assert page.source_combo.count() == 3
    assert page.source_combo.currentText() == "服务器已有镜像"
    assert page.source_stack.currentIndex() == 0
    assert "无需填写仓库地址" in page.source_hint.text()
    page.source_combo.setCurrentIndex(2)
    assert page.source_stack.currentIndex() == 2
    assert "本地不需要安装 Docker Desktop" in page.source_hint.text()
    page.source_combo.setCurrentIndex(1)
    assert page.source_stack.currentIndex() == 1
    assert "quay.io/ascend/vllm-ascend" in page.registry_ref_edit.placeholderText()
    assert "确需制作新 UCM 镜像" in page.hint.text()
    assert "无需填写安装包或构建" in page.hint.text()


def test_image_page_auto_ucm_flow(qapp, tmp_path, fake_ssh):
    """进入页面自动扫描镜像并检查 UCM：发现已装镜像→提示可跳过并登记；
    构建区始终常驻（是否构建由用户决定）。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    fake_ssh.add_default(r"^docker info", stdout="ok\n")
    fake_ssh.add_default(
        r"images --format",
        stdout=("quay.io/ascend/vllm-ascend\tv0.30.0rc2\tid1\t10GB\t2026-08-01\n"
                "ucm-engine\tv0.9\tid2\t5GB\t2026-09-01\n"
                "ucm-engine\tv0.8\tid3\t5GB\t2026-08-01\n"))
    # 疑似 UCM 镜像的 pip freeze 检查：返回已安装 uc-manager 0.9.0
    fake_ssh.add_default(r"grep -iE", stdout="uc-manager==0.9.0\n")

    ctx = AppContext(ServerRegistry(tmp_path))
    server = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [server]
    page = ImagePage(ctx)
    page.on_enter()
    assert _wait_panel(page.panel, qapp), "镜像扫描任务超时"
    qapp.processEvents()

    # 状态行给出「可跳过」引导（不显示版本号），并登记本服务器使用的 UCM 镜像
    assert "ucm-engine:v0.9" in page.scan_state_label.text()
    assert "0.9.0" not in page.scan_state_label.text()
    assert "跳过" in page.scan_state_label.text()
    assert ctx.images[server.id] == "ucm-engine:v0.9"
    # short-circuit：找到第一个已装 UCM 镜像后不再检查剩余疑似镜像
    runs = [c.executed_command for c in fake_ssh.instances[0].channels
            if c.executed_command.startswith("docker run")]
    assert len(runs) == 1, "发现已装 UCM 镜像后应停止检查剩余疑似镜像"
    # 构建区常驻：无论扫描结果如何都在页面上
    assert page.build_box is not None


def test_image_page_refresh_populates_combo(qapp, tmp_path, fake_ssh):
    """回归测试：刷新镜像列表后下拉框必须填充（日志有数据而下拉框空的 bug）。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import combo_ref
    from ucm_deployer.gui.widgets.image_page import ImagePage

    fake_ssh.add_default(r"^docker info", stdout="")
    fake_ssh.add_default(
        r"images --format",
        stdout=("repo1\tv1\tid1\t18.2GB\t2026-08-01 10:00:00\n"
                "repo2\tv2\tid2\t9.9GB\t2026-07-01 09:00:00\n"
                "ucm-engine\tv0.1\tid3\t5GB\t2026-09-01 08:00:00\n"))

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.selected = [ServerInfo.create(name="n1", host="127.0.0.1")]
    page = ImagePage(ctx)
    page._scan_images()
    assert _wait_panel(page.panel, qapp), "刷新镜像列表超时"
    qapp.processEvents()

    assert page.image_combo.count() == 3, "下拉框应填充服务器上的镜像列表"
    assert combo_ref(page.image_combo) != "", "应默认选中一个镜像"
    # 疑似 UCM 镜像排在最前
    assert combo_ref(page.image_combo) == "ucm-engine:v0.1"
    # 默认镜像名已按所选镜像自动建议（<基础镜像名>:ucm）
    assert page.tag_edit.text().strip() == "ucm-engine:ucm"
    # 无已安装 UCM 的镜像：状态行报「找不到」（镜像下拉仍正常填充）
    assert "找不到" in page.scan_state_label.text()
    assert "构建" in page.scan_state_label.text()


def test_scan_images_progress_completes(qapp, tmp_path, fake_ssh):
    """扫描发现 UCM 镜像（提前停止检查剩余疑似镜像）后，任务进度应到 100%。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    fake_ssh.add_default(r"^docker info", stdout="ok\n")
    fake_ssh.add_default(
        r"images --format",
        stdout=("ucm-engine\tv0.9\tid1\t5GB\t2026-09-01\n"
                "ucm-engine\tv0.8\tid2\t5GB\t2026-08-01\n"))
    fake_ssh.add_default(r"grep -iE", stdout="uc-manager==0.9.0\n")

    ctx = AppContext(ServerRegistry(tmp_path))
    server = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [server]
    page = ImagePage(ctx)
    page.show()   # compact 进度条仅在实际显示时更新（与真实使用一致）
    qapp.processEvents()
    page._scan_images()
    assert _wait_panel(page.panel, qapp), "扫描任务超时"
    qapp.processEvents()

    assert page.panel.compact_bar.value() == 100, \
        f"扫描完成（发现 UCM 镜像提前停止）后进度应为 100%: {page.panel.compact_bar.value()}"
    assert page.panel.compact_bar.format() == "100%"
    assert "发现已有 UCM 镜像" in page.scan_state_label.text()


def test_server_switch_clears_stale_state(qapp, tmp_path, fake_ssh):
    """切换服务器：上一台的镜像/命令/设备信息不得残留。

    场景：A（docker 可用，有 UCM 镜像）完成步骤2/3 后，
    切到 B（docker 命令全部失败）再进步骤2/3，页面应清空并提示失败，
    而不是继续显示 A 的镜像。
    """
    import time as _t

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import combo_ref
    from ucm_deployer.gui.widgets.container_page import ContainerPage
    from ucm_deployer.gui.widgets.image_page import ImagePage

    def _wait_quick(page):
        deadline = _t.time() + 15
        while page._quick_tasks and _t.time() < deadline:
            qapp.processEvents()
            _t.sleep(0.05)
        qapp.processEvents()

    # 服务器 A：docker 可用，镜像列表含已装 UCM 的镜像
    fake_ssh.add_default(r"^docker info", stdout="ok\n")
    fake_ssh.add_default(
        r"images --format", stdout="ucm-engine\tv0.9\tid1\t5GB\t2026-09-01\n")
    fake_ssh.add_default(r"grep -iE", stdout="uc-manager==0.9.0\n")

    ctx = AppContext(ServerRegistry(tmp_path))
    a = ServerInfo.create(name="A", host="127.0.0.1")
    b = ServerInfo.create(name="B", host="127.0.0.2")
    ctx.selected = [a]
    img_page = ImagePage(ctx)
    ctr_page = ContainerPage(ctx)
    img_page.show()
    ctr_page.show()
    qapp.processEvents()

    img_page.on_enter()
    assert _wait_panel(img_page.panel, qapp), "A 扫描任务超时"
    ctr_page.on_enter()
    _wait_quick(ctr_page)
    # 基线：A 上镜像下拉已填充
    assert combo_ref(img_page.image_combo) == "ucm-engine:v0.9"

    # 切到 B：所有远端命令失败（模拟 docker 未安装）
    ctx.selected = [b]
    fake_ssh.add_default(r"", exit_code=1)
    img_page.on_enter()
    assert _wait_panel(img_page.panel, qapp), "B 扫描任务超时"
    ctr_page.on_enter()
    _wait_quick(ctr_page)
    qapp.processEvents()

    # 步骤2：不再显示 A 的镜像；状态行提示扫描失败
    assert combo_ref(img_page.image_combo) == "", \
        "切换服务器后不得残留上一台的镜像列表"
    assert "扫描失败" in img_page.scan_state_label.text()
    # 步骤3：镜像下拉清空、UCM 状态提示失败、旧命令与设备探测结果清空
    assert combo_ref(ctr_page.image_combo) == "", \
        "切换服务器后不得残留上一台的镜像列表"
    assert "获取失败" in ctr_page.ucm_check_label.text()
    assert ctr_page.cmd_edit.toPlainText() == "", \
        "切换服务器后应清空上一台的 docker run 命令"
    assert not ctr_page._ascend_devices, \
        "切换服务器后不得残留上一台的设备节点"


def test_image_page_apply_images_triggers_runtime_probe(qapp, tmp_path, monkeypatch):
    """fill_image_combo 会阻断信号，刷新后必须手动触发运行时探测。"""
    from ucm_deployer.core.models import DockerImage, ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.selected = [ServerInfo.create(name="n1", host=UNREACHABLE_HOST,
                                      port=UNREACHABLE_PORT)]
    page = ImagePage(ctx)
    calls = []
    monkeypatch.setattr(page, "_on_base_image_changed",
                        lambda ref: calls.append(ref))
    page._images = [DockerImage("quay.io/ascend/vllm-ascend",
                                "v0.30.0rc2-a5-openeuler", "id", "10GB")]
    page._apply_images()
    assert calls == ["quay.io/ascend/vllm-ascend:v0.30.0rc2-a5-openeuler"]


def test_image_page_runtime_updates_package_suggestions(qapp, tmp_path, monkeypatch):
    """选中镜像后展示运行时，并按运行时给出精确 wheel 建议/校验。"""
    from ucm_deployer.core.image_builder import ImageRuntimeInfo
    from ucm_deployer.core.models import (
        DeviceInfo, DeviceType, DockerImage, ServerInfo, UCMInfo)
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import combo_ref, fill_image_combo
    from ucm_deployer.gui.widgets.image_page import ImagePage

    ref = "quay.io/ascend/vllm-ascend:v0.30.0rc2-a5-openeuler"
    ctx = AppContext(ServerRegistry(tmp_path))
    server = ServerInfo.create(name="n1", host=UNREACHABLE_HOST,
                               port=UNREACHABLE_PORT)
    ctx.selected = [server]
    ctx.devices = {server.id: DeviceInfo(
        DeviceType.ASCEND, "Ascend950PR", 8, arch="aarch64")}
    page = ImagePage(ctx)
    fill_image_combo(page.image_combo,
                     [DockerImage("quay.io/ascend/vllm-ascend",
                                  "v0.30.0rc2-a5-openeuler", "id", "10GB")],
                     current=ref)
    assert combo_ref(page.image_combo) == ref

    ucm = tmp_path / (
        "uc_manager_cann920_a5-0.9.0rc3-cp312-cp312-"
        "manylinux_2_34_aarch64.whl")
    wrapt = tmp_path / (
        "wrapt-1.17.2-cp312-cp312-"
        "manylinux_2_17_aarch64.manylinux2014_aarch64.whl")
    ucm.write_bytes(b"PK")
    wrapt.write_bytes(b"PK")
    page.ucm_whl_edit.setText(str(ucm))
    page.wrapt_whl_edit.setText(str(wrapt))

    runtime = ImageRuntimeInfo(
        python_version="3.12", python_abi="cp312", arch="aarch64",
        glibc_version="2.34", cann_version="9.2", variant="a5", probe_ok=True)
    monkeypatch.setattr(
        page, "_run_quick",
        lambda fn, on_done: on_done((runtime, UCMInfo()), None))
    page._on_base_image_changed(ref)

    assert "Python 3.12" in page.runtime_label.text()
    assert "CANN 9.2" in page.runtime_label.text()
    assert "A5" in page.runtime_label.text()
    assert ("建议 UCM：uc_manager_cann920_a5-*-cp312-cp312-"
            "manylinux_2_34_aarch64.whl") in page.runtime_label.text()
    assert ("建议 wrapt：wrapt-1.17.2-cp312-cp312-"
            "manylinux_2_17_aarch64.manylinux2014_aarch64.whl") \
        in page.runtime_label.text()
    assert "与基础镜像运行时匹配" in page.ucm_fb.text()
    assert "与基础镜像运行时匹配" in page.wrapt_fb.text()


def test_image_page_pulls_registry_image_on_server(qapp, tmp_path, fake_ssh):
    """仓库镜像由目标服务器 docker pull，本地无需 Docker，成功后切回已有镜像。"""
    from ucm_deployer.core.models import DeviceInfo, DeviceType, ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import combo_ref
    from ucm_deployer.gui.widgets.image_page import ImagePage

    fake_ssh.add_default(r"^docker info", stdout="")
    fake_ssh.add_default(r"^docker pull", stdout="Status: Downloaded\n")
    fake_ssh.add_default(r"docker image inspect", stdout="")
    ref = "quay.io/ascend/vllm-ascend:v0.30.0rc2-a5-openeuler"
    # 拉取完成后的自动扫描会重新读取镜像列表（含刚拉取的镜像）
    fake_ssh.add_default(
        r"images --format",
        stdout=("quay.io/ascend/vllm-ascend"
                "\tv0.30.0rc2-a5-openeuler\tid9\t10GB\t2026-01-01\n"))

    ctx = AppContext(ServerRegistry(tmp_path))
    server = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [server]
    ctx.devices = {server.id: DeviceInfo(
        DeviceType.ASCEND, "Ascend950PR", 8, arch="aarch64")}
    page = ImagePage(ctx)
    page.registry_ref_edit.setText(ref)
    page.source_combo.setCurrentIndex(2)
    assert page.pull_command_edit.toPlainText() == (
        f"docker pull --platform linux/arm64 {ref}")
    page._pull_registry_image()

    assert _wait_panel(page.panel, qapp), "服务器拉取镜像任务超时"
    assert ctx.images[server.id] == ref
    assert page.source_combo.currentText() == "服务器已有镜像"
    assert combo_ref(page.image_combo) == ref
    commands = [c.executed_command for c in fake_ssh.instances[0].channels]
    pull = [c for c in commands if c.startswith("docker pull")][-1]
    assert pull == f"docker pull '--platform' linux/arm64 {ref}"
    assert not any(c.startswith("docker save") for c in commands)

    page.source_combo.setCurrentIndex(2)
    malicious = f"docker pull --platform linux/arm64 {ref}; touch /tmp/ucm-pwned"
    page.pull_command_edit.setPlainText(malicious)
    page._pull_registry_image()
    assert _wait_panel(page.panel, qapp), "服务器拉取镜像任务超时"
    # 拉取完成后的自动扫描会另开连接；定位实际执行 docker pull 的那条连接
    pull_inst = next(i for i in reversed(fake_ssh.instances)
                     if any(c.executed_command.startswith("docker pull")
                            for c in i.channels))
    commands = [c.executed_command for c in pull_inst.channels]
    pull = next(c for c in commands if c.startswith("docker pull"))
    assert "; touch /tmp/ucm-pwned" not in pull
    assert f"'{ref};' touch /tmp/ucm-pwned" in pull


def test_image_page_tag_suggest_follows_ucm_whl(qapp, tmp_path):
    """新镜像名建议：选择 UCM whl 后带版本号；用户手动编辑后不再覆盖。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import fill_image_combo
    from ucm_deployer.gui.widgets.image_page import ImagePage
    from ucm_deployer.core.models import DockerImage

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ImagePage(ctx)
    fill_image_combo(page.image_combo,
                     [DockerImage("vllm-ascend", "v0.23.0-a3", "i", "18GB")],
                     current="vllm-ascend:v0.23.0-a3")
    # fill_image_combo 内部 blockSignals，手动触发建议（与 _apply_images 一致）
    page._suggest_tag_if_empty()
    qapp.processEvents()
    assert page.tag_edit.text() == "vllm-ascend:ucm"

    # 选择 UCM whl -> 建议名带上版本号
    ucm = tmp_path / "uc_manager-0.8.0.dev20261015-py3-none-any.whl"
    ucm.write_bytes(b"PK")
    page.ucm_whl_edit.setText(str(ucm))
    qapp.processEvents()
    assert page.tag_edit.text() == "vllm-ascend:ucm-0.8.0.dev20261015"

    # 用户手动编辑 -> 自动建议停止覆盖
    page.tag_edit.setText("my-custom-image:1")
    qapp.processEvents()
    ucm2 = tmp_path / "uc_manager-9.9.9-py3-none-any.whl"
    ucm2.write_bytes(b"PK")
    page.ucm_whl_edit.setText(str(ucm2))
    qapp.processEvents()
    assert page.tag_edit.text() == "my-custom-image:1"


def test_image_page_whl_instant_feedback(qapp, tmp_path):
    """whl 选择即时反馈：文件存在性 + 架构标记解析。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.selected = [ServerInfo.create(name="n1", host=UNREACHABLE_HOST,
                                      port=UNREACHABLE_PORT)]
    page = ImagePage(ctx)

    wrapt = tmp_path / "wrapt-1.17.2-cp39-cp39-manylinux2014_aarch64.whl"
    wrapt.write_bytes(b"PK")
    page.wrapt_whl_edit.setText(str(wrapt))
    qapp.processEvents()
    assert "包名 wrapt" in page.wrapt_fb.text()
    assert "Python cp39" in page.wrapt_fb.text()
    assert "架构 aarch64" in page.wrapt_fb.text()
    assert "glibc ≥ 2.17" in page.wrapt_fb.text()
    # 即时反馈不提示「未能确认…跳过校验」（完整提示只在「校验匹配」给出），
    # 未探测基础镜像时由「等待基础镜像运行时检测」文案兜底
    assert "未能确认" not in page.wrapt_fb.text()
    assert "等待基础镜像运行时检测" in page.wrapt_fb.text()

    ucm = tmp_path / "uc_manager-0.2.1-py3-none-any.whl"
    ucm.write_bytes(b"PK")
    page.ucm_whl_edit.setText(str(ucm))
    qapp.processEvents()
    assert "包名 uc-manager" in page.ucm_fb.text()
    assert "Python py3" in page.ucm_fb.text()
    assert "架构 通用" in page.ucm_fb.text()
    assert "通用 UCM 包" in page.ucm_fb.text()

    page.ucm_whl_edit.setText(str(tmp_path / "missing.whl"))
    qapp.processEvents()
    assert "文件不存在" in page.ucm_fb.text()


def test_image_page_platform_label(qapp, tmp_path):
    from ucm_deployer.core.models import DeviceInfo, DeviceType, ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.image_page import ImagePage

    ctx = AppContext(ServerRegistry(tmp_path))
    page = ImagePage(ctx)
    page._update_platform_label()
    assert "未探测设备" in page.platform_label.text()

    s = ServerInfo.create(name="n", host="10.0.0.1")
    ctx.selected = [s]
    ctx.devices = {s.id: DeviceInfo(DeviceType.ASCEND, "Ascend 910B3", 8)}
    page._update_platform_label()
    assert "ascend" in page.platform_label.text()

    ctx.devices = {s.id: DeviceInfo(DeviceType.NVIDIA, "NVIDIA A800", 8)}
    page._update_platform_label()
    assert "cuda" in page.platform_label.text()


# ============================================================ 步骤3：命令生成
def test_container_page_command_gen(qapp, tmp_path):
    """命令生成：卡数全量映射、NVIDIA 模板带 --runtime/-p、命令可编辑。"""
    from ucm_deployer.core.models import (DeviceInfo, DeviceType, DockerImage,
                                          ServerInfo)
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import fill_image_combo
    from ucm_deployer.gui.widgets.container_page import ContainerPage
    from PySide6.QtWidgets import QScrollArea

    ctx = AppContext(ServerRegistry(tmp_path))
    s1 = ServerInfo.create(name="n1", host=UNREACHABLE_HOST, port=UNREACHABLE_PORT)
    ctx.selected = [s1]
    ctx.devices = {s1.id: DeviceInfo(DeviceType.ASCEND, "Ascend 910B3", 8)}
    ctx.images = {s1.id: "img:t1"}

    page = ContainerPage(ctx)
    page._ascend_devices = [
        f"/dev/davinci{i}" for i in range(8)
    ] + ["/dev/davinci_manager", "/dev/devmm_svm", "/dev/hisi_hdc"]
    page._ascend_mounts = [("/usr/local/Ascend/driver", "/usr/local/Ascend/driver")]
    # 排版回归：不再使用滚动容器（内容须一屏可见）
    assert page.findChild(QScrollArea) is None
    fill_image_combo(page.image_combo, [DockerImage("img", "t1", "i", "1GB")],
                     current="img:t1")
    page._regen()
    qapp.processEvents()

    cmd = page.command_text()
    assert cmd.startswith("docker run -itd")
    assert "--entrypoint /bin/bash" in cmd
    assert not cmd.rstrip().endswith("bash")
    assert "--device /dev/davinci7" in cmd          # 8 卡全量映射
    assert "--device /dev/davinci_manager" in cmd
    assert "--net=host" in cmd

    # Ascend 950PR 等新型号：仅映射服务器实际存在的设备节点
    page._ascend_devices = [
        "/dev/davinci0", "/dev/davinci1", "/dev/davinci2",
        "/dev/davinci3", "/dev/davinci4", "/dev/davinci5",
        "/dev/davinci6", "/dev/davinci7", "/dev/davinci_manager",
        "/dev/hisi_hdc",
    ]
    page._regen()
    qapp.processEvents()
    cmd = page.command_text()
    assert "--device /dev/hisi_hdc" in cmd
    assert "/dev/devmm_svm" not in cmd

    # 命令可直接编辑，创建时按编辑框内容执行
    page.cmd_edit.setPlainText(
        "docker run -itd --entrypoint /bin/bash --name edited img:t1")
    assert page.command_text().startswith(
        "docker run -itd --entrypoint /bin/bash --name edited")

    # NVIDIA 设备 -> --runtime nvidia + 端口映射
    ctx.devices = {s1.id: DeviceInfo(DeviceType.NVIDIA, "NVIDIA A800", 8)}
    fill_image_combo(page.image_combo, [DockerImage("img", "t1", "i", "1GB")],
                     current="img:t1")
    page._regen()
    qapp.processEvents()
    cmd = page.command_text()
    assert "--runtime nvidia" in cmd
    assert "--entrypoint /bin/bash" in cmd
    assert not cmd.rstrip().endswith("bash")
    assert "-p 8000:8000" in cmd
    assert "davinci" not in cmd


def test_container_page_kv_and_mounts(qapp, tmp_path):
    """统一挂载表默认为空：KV Cache（同路径锁定）+ 模型 + 自定义，一套按钮。"""
    from PySide6.QtCore import Qt

    from ucm_deployer.core.models import DeviceInfo, DeviceType, DockerImage, ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import fill_image_combo
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    s1 = ServerInfo.create(name="n1", host=UNREACHABLE_HOST, port=UNREACHABLE_PORT)
    ctx.selected = [s1]
    ctx.devices = {s1.id: DeviceInfo(DeviceType.ASCEND, "Ascend 910B3", 8)}
    ctx.images = {s1.id: "img:t1"}

    page = ContainerPage(ctx)
    page._ascend_devices = [
        f"/dev/davinci{i}" for i in range(8)
    ] + ["/dev/davinci_manager", "/dev/devmm_svm", "/dev/hisi_hdc"]
    page._ascend_mounts = [("/usr/local/Ascend/driver", "/usr/local/Ascend/driver")]
    fill_image_combo(page.image_combo, [DockerImage("img", "t1", "i", "1GB")],
                     current="img:t1")

    # 挂载表默认为空（不挂载任何目录）
    assert page.mount_table.rowCount() == 0

    # KV Cache：容器内路径自动同路径锁定
    page.mount_type.setCurrentIndex(0)
    page.mount_host.edit.setText("/mnt/kvcache1")
    page._mount_add()
    page.mount_host.edit.setText("/mnt/kvcache2")
    page._mount_add()
    kv_row = [r for r in range(page.mount_table.rowCount())
              if page.mount_table.item(r, 0).text() == "KV Cache"]
    assert len(kv_row) == 2
    for r in kv_row:
        assert page.mount_table.item(r, 2).text() == \
            page.mount_table.item(r, 1).text(), "KV 行容器内路径=宿主机路径"
        assert not (page.mount_table.item(r, 2).flags() & Qt.ItemIsEditable), \
            "KV 行容器内路径应锁定不可编辑"

    # 模型：通过「➕ 添加」添加一行
    page.mount_type.setCurrentIndex(1)
    page.mount_host.edit.setText("/data/models/Qwen3")
    page.mount_container.setText("/models")
    page._mount_add()

    # 自定义挂载
    page.mount_type.setCurrentIndex(2)
    page.mount_host.edit.setText("/workspace/logs")
    page.mount_container.setText("/logs")
    page._mount_add()

    # 模型行重复添加被拦截（仍只有一行模型）
    page.mount_type.setCurrentIndex(1)
    page.mount_host.edit.setText("/data/other")
    page._mount_add()
    qapp.processEvents()
    model_rows = [r for r in range(page.mount_table.rowCount())
                  if page.mount_table.item(r, 0).text() == "模型"]
    assert len(model_rows) == 1, "模型挂载仅允许一行"

    page._regen()
    cmd = page.command_text()
    assert "-v /mnt/kvcache1:/mnt/kvcache1" in cmd
    assert "-v /mnt/kvcache2:/mnt/kvcache2" in cmd
    assert "-v /data/models/Qwen3:/models:ro" in cmd
    assert "-v /workspace/logs:/logs" in cmd

    # 删除选中行后命令不再包含该挂载
    page.mount_table.selectRow(kv_row[0])
    page._mount_del()
    page._regen()
    cmd = page.command_text()
    assert "/mnt/kvcache1" not in cmd
    assert "-v /mnt/kvcache2:/mnt/kvcache2" in cmd


def test_container_page_mount_check_selected(qapp, tmp_path, fake_ssh, monkeypatch):
    """挂载校验按选中行：KV 行间同文件系统硬判断；模型/自定义行只报信息。"""
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtWidgets import QMessageBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    # fake_ssh 按 LIFO 匹配（后注册优先）：generic 兜底脚本须最先注册
    fake_ssh.add_default(r"df --output",
                         stdout="Device\tType\n/dev/sdc1\tnfs\n")
    fake_ssh.add_default(r"df --output.*kvcache1",
                         stdout="Device\tType\n/dev/sda1\text4\n")
    fake_ssh.add_default(r"df --output.*kvcache2",
                         stdout="Device\tType\n/dev/sdb1\text4\n")

    boxes = []
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda *a, **k: (boxes.append(a[2] if len(a) > 2 else ""),
                                      QMessageBox.StandardButton.Ok)[1]))
    monkeypatch.setattr(
        QMessageBox, "exec",
        lambda self, *a, **k: (boxes.append(self.text()),
                               QMessageBox.StandardButton.Ok)[1])

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)
    page._add_mount_row("KV Cache", "/mnt/kvcache1", "/mnt/kvcache1",
                        False, lock_container=True)
    page._add_mount_row("KV Cache", "/mnt/kvcache2", "/mnt/kvcache2",
                        False, lock_container=True)
    page._add_mount_row("自定义", "/data/other", "/other", False)

    def wait_quick():
        import time as _t
        deadline = _t.time() + 15
        while page._quick_tasks and _t.time() < deadline:
            qapp.processEvents()
            _t.sleep(0.05)
        qapp.processEvents()

    # 未选中任何行 → 提示先选择
    page._kv_check()
    assert any("选中" in b for b in boxes), boxes

    # 选中两个 KV 行但位于不同文件系统 → 失败（行0=KV1, 行1=KV2, 行2=自定义）
    sel = page.mount_table.selectionModel()
    sel.select(page.mount_table.model().index(0, 0),
               QItemSelectionModel.Select | QItemSelectionModel.Rows)
    sel.select(page.mount_table.model().index(1, 0),
               QItemSelectionModel.Select | QItemSelectionModel.Rows)
    page._kv_check()
    wait_quick()
    assert any("不在同一文件系统" in b for b in boxes), boxes

    # 选中 KV1 + 自定义行：KV 单行不触发同源判断；自定义行只报文件系统信息
    boxes.clear()
    sel.select(page.mount_table.model().index(1, 0),
               QItemSelectionModel.Deselect | QItemSelectionModel.Rows)
    sel.select(page.mount_table.model().index(2, 0),
               QItemSelectionModel.Select | QItemSelectionModel.Rows)
    page._kv_check()
    wait_quick()
    assert any("位于 /dev/sdc1" in b for b in boxes), boxes
    assert not any("不在同一文件系统" in b for b in boxes), boxes


def test_container_page_mount_context_menu_and_rename(qapp, tmp_path):
    """模块2 改名「容器目录映射」；移除/校验按钮撤除、改右键菜单。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QGroupBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    ctx = AppContext(ServerRegistry(tmp_path))
    ctx.selected = [ServerInfo.create(name="n1", host="127.0.0.1")]
    page = ContainerPage(ctx)

    boxes = [b.title() for b in page.findChildren(QGroupBox)]
    assert any(b.startswith("2. 容器目录映射") for b in boxes), boxes

    assert page.mount_table.contextMenuPolicy() == Qt.CustomContextMenu
    # 旧按钮已撤除（不再有 移除选中/校验选中 文本按钮）
    from PySide6.QtWidgets import QPushButton
    btn_texts = [b.text() for b in page.findChildren(QPushButton)]
    assert not any("移除选中" in t for t in btn_texts), btn_texts
    assert not any("校验选中挂载" in t for t in btn_texts), btn_texts
    assert any("新增远端挂载" in t for t in btn_texts), btn_texts


def test_container_page_remote_mount_nfs(qapp, tmp_path, fake_ssh):
    """新增远端挂载（NFS over RDMA）：命令预览正确；执行时写入 fstab
    并按条目挂载（mkdir → fstab+mount 脚本），成功后把目录加入映射表
    （KV Cache）。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import RemoteMountDialog
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    fake_ssh.add_default(r"^mkdir -p /mnt/fs1", stdout="")
    fake_ssh.add_default(r'cp -p "\$FSTAB"', stdout="")

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)

    dlg = RemoteMountDialog(page)
    assert dlg.mode_combo.currentIndex() == 0
    # 对话框含常驻挂载风险提示；validate 拦截系统关键目录/根目录
    from PySide6.QtWidgets import QLabel
    labels = [w.text() for w in dlg.findChildren(QLabel)]
    assert any("挂载风险提示" in t and "宕机" in t for t in labels), labels
    assert dlg.mount_command() == (
        "mount -t nfs -o vers=3,nolock,proto=rdma,nconnect=8 :/fs1 /mnt/fs1")
    dlg.peer_edit.setText("192.168.1.10")
    assert dlg.validate() is None            # /mnt/fs1 合法
    dlg.dir_edit.setText("/bin")
    assert "系统关键目录" in (dlg.validate() or "")
    dlg.dir_edit.setText("/usr/local/bin")
    assert "系统关键目录" in (dlg.validate() or "")
    dlg.dir_edit.setText("/")
    assert "根目录" in (dlg.validate() or "")
    dlg.dir_edit.setText("/mnt/fs1")
    assert dlg.mount_command() == (
        "mount -t nfs -o vers=3,nolock,proto=rdma,nconnect=8 "
        "192.168.1.10:/fs1 /mnt/fs1")
    # fs 名变化 → 默认目录自动跟随；手动编辑后不再跟随
    dlg.fs_edit.setText("fs2")
    assert dlg.dir_edit.text() == "/mnt/fs2"
    dlg.dir_edit.setText("/data/fs2")
    dlg.dir_edit.textEdited.emit("/data/fs2")   # 模拟用户手动编辑
    dlg.fs_edit.setText("fs3")
    assert dlg.dir_edit.text() == "/data/fs2"
    dlg.fs_edit.setText("fs1")
    dlg.dir_edit.setText("/mnt/fs1")

    dlg.table_type_combo.setCurrentIndex(0)     # KV Cache
    page._remote_mount_execute(dlg, s)
    import time as _t
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents()
        _t.sleep(0.05)
    qapp.processEvents()

    assert page.mount_table.rowCount() == 1
    assert page.mount_table.item(0, 0).text() == "KV Cache"
    assert page.mount_table.item(0, 1).text() == "/mnt/fs1"
    assert page.mount_table.item(0, 2).text() == "/mnt/fs1"
    cmds = [c.executed_command for c in fake_ssh.instances[0].channels]
    assert any("mkdir -p /mnt/fs1" in c for c in cmds), cmds
    script = next(c for c in cmds if "trap rollback ERR" in c)
    assert 'mount "$DIR"' in script and 'mountpoint -q "$DIR"' in script
    assert "192.168.1.10:/fs1" in script and "_netdev,nofail" in script


def test_container_page_remote_mount_dtfs(qapp, tmp_path, fake_ssh,
                                          monkeypatch):
    """DTFS 挂载：命令格式 cid/dn=dns_local；挂载失败时提示且不加行。"""
    from PySide6.QtWidgets import QMessageBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import RemoteMountDialog
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *a, **k: (warnings.append(a[2] if len(a) > 2 else ""),
                                      QMessageBox.StandardButton.Ok)[1]))

    # 未注册 mkdir/mount 命令 → fake_ssh 返回 127 → 挂载失败
    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)

    dlg = RemoteMountDialog(page)
    dlg.mode_combo.setCurrentIndex(1)           # DTFS
    assert dlg.peer_label.text() == "远端 CID"
    dlg.peer_edit.setText("2200cc05777c3ef2")
    dlg.fs_edit.setText("fs1")
    dlg.dir_edit.setText("/mnt/fs1")
    assert dlg.mount_command() == (
        "mount -t dtfs -o rw,eventual,cid=2200cc05777c3ef2,"
        "dn=dns_local /fs1 /mnt/fs1")

    page._remote_mount_execute(dlg, s)
    import time as _t
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents()
        _t.sleep(0.05)
    qapp.processEvents()

    assert warnings and "挂载" in warnings[0], warnings
    assert page.mount_table.rowCount() == 0


def test_container_page_remote_mount_fstab(qapp, tmp_path, fake_ssh):
    """新增远端挂载默认写入 /etc/fstab：脚本含备份/查重/防护选项条目，
    并按 fstab 条目立即挂载；成功后目录自动加入映射表；弹框无复选框。"""
    from PySide6.QtWidgets import QCheckBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import RemoteMountDialog
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    fake_ssh.add_default(r"^mkdir -p /mnt/fs1", stdout="")
    fake_ssh.add_default(r'cp -p "\$FSTAB"',
                         stdout="[fstab] 已写入 /etc/fstab")

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)

    dlg = RemoteMountDialog(page)
    assert dlg.findChildren(QCheckBox) == []     # 不再询问，默认写入
    dlg.peer_edit.setText("192.168.1.10")
    dlg.fs_edit.setText("fs1")
    dlg.dir_edit.setText("/mnt/fs1")
    entry = ("192.168.1.10:/fs1  /mnt/fs1  nfs  "
             "vers=3,nolock,proto=rdma,nconnect=8,_netdev,nofail  0  0")
    assert dlg.fstab_entry() == entry

    page._remote_mount_execute(dlg, s)
    import time as _t
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents()
        _t.sleep(0.05)
    qapp.processEvents()

    # fstab 写入脚本包含备份/查重/校验/完整条目，并按条目立即挂载
    cmds = [c.executed_command for c in fake_ssh.instances[0].channels]
    script = next(c for c in cmds if "trap rollback ERR" in c)
    assert "trap rollback ERR" in script
    assert "sed -E -i" in script and "/mnt/fs1" in script
    assert "findmnt --verify" in script
    assert "192.168.1.10:/fs1" in script and "_netdev,nofail" in script
    assert ",bg" not in script
    assert 'mount "$DIR"' in script and 'mountpoint -q "$DIR"' in script
    assert page.mount_table.rowCount() == 1
    assert page.mount_table.item(0, 0).text() == "KV Cache"


def test_container_page_remote_mount_fstab_rollback(qapp, tmp_path, fake_ssh,
                                                    monkeypatch):
    """写入/挂载失败：脚本自动回滚 fstab（等效失败不写入），
    目录不加入映射表并弹窗提示。"""
    from PySide6.QtWidgets import QMessageBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.common import RemoteMountDialog
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *a, **k: (warnings.append(a[2] if len(a) > 2 else ""),
                                      QMessageBox.StandardButton.Ok)[1]))

    fake_ssh.add_default(r"^mkdir -p /mnt/fs1", stdout="")
    fake_ssh.add_default(r'cp -p "\$FSTAB"', stdout="permission denied",
                         exit_code=1)

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)

    dlg = RemoteMountDialog(page)
    dlg.peer_edit.setText("192.168.1.10")
    dlg.fs_edit.setText("fs1")
    dlg.dir_edit.setText("/mnt/fs1")
    page._remote_mount_execute(dlg, s)
    import time as _t
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents()
        _t.sleep(0.05)
    qapp.processEvents()

    # 失败 → fstab 已回滚（无残留条目）、目录不加入映射表、明确提示
    assert page.mount_table.rowCount() == 0
    assert warnings and "已自动回滚" in warnings[0], warnings


def test_check_container_ucm_status_messages(qapp, tmp_path, fake_ssh,
                                             monkeypatch):
    """检查容器 UCM：状态栏简短且指明容器；任务标题带容器名；
    创建失败后检查同名旧容器须弹窗确认，澄清说明进日志而非状态栏。"""
    from PySide6.QtWidgets import QMessageBox

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.container_page import ContainerPage

    fake_ssh.add_default(r"docker inspect", stdout="true\n")
    fake_ssh.add_default(r"grep -iE", stdout="uc-manager==0.9.0\n")

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page = ContainerPage(ctx)
    page.name_edit.setText("ucm-vllm")
    page.show()   # compact 状态栏仅在实际显示时更新（与真实使用一致）
    qapp.processEvents()

    # 容器存在且已装 UCM：状态栏简短显示结果并指明容器（不再笼统「完成」）
    page._check_container_ucm()
    assert _wait_panel(page.panel, qapp), "检查容器 UCM 超时"
    qapp.processEvents()
    status = page.panel.compact_status.text()
    assert "已安装 UCM 0.9.0" in status
    assert "ucm-vllm" in status
    assert "同名容器" not in status, "状态栏应保持简短，澄清说明只进日志"
    assert page.panel.title_label.text() == "检查容器 UCM（ucm-vllm）"
    assert ctx.containers[s.id] == "ucm-vllm"

    # 创建失败后再检查同名容器：先弹窗确认检查对象；日志写明澄清说明
    page._create_failed[s.id] = "ucm-vllm"
    asked = []
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: (asked.append(a[2] if len(a) > 2 else ""),
                                      QMessageBox.StandardButton.Yes)[1]))
    fake_ssh.add_default(r"docker inspect", stdout="true\n")
    fake_ssh.add_default(r"grep -iE", stdout="uc-manager==0.9.0\n")
    page._check_container_ucm()
    assert _wait_panel(page.panel, qapp), "检查容器 UCM 超时"
    qapp.processEvents()
    assert asked and "同名旧容器" in asked[0], "应先弹窗确认检查对象"
    assert "已安装 UCM 0.9.0" in page.panel.compact_status.text()
    log_text = page.panel._logs[page.panel._threads[0]].toPlainText()
    assert "同名容器" in log_text and "本次创建未成功" in log_text

    # 容器内未装 UCM：任务失败，错误信息指明容器与原因
    page._create_failed[s.id] = ""
    fake_ssh.add_default(r"docker inspect", stdout="true\n")
    fake_ssh.add_default(r"grep -iE", stdout="")
    page._check_container_ucm()
    assert _wait_panel(page.panel, qapp), "检查容器 UCM 超时"
    qapp.processEvents()
    status = page.panel.compact_status.text()
    assert "未检测到 UCM" in status
    assert "ucm-vllm" in status


def test_task_panel_export_log(qapp, tmp_path, fake_ssh, monkeypatch):
    """任务记录「⬇ 导出日志」：当前页签日志导出为 UTF-8 文件；空日志被拦截。"""
    from PySide6.QtWidgets import QFileDialog

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.gui.widgets.common import ParallelTaskPanel

    s = ServerInfo.create(name="n1", host="127.0.0.1")
    panel = ParallelTaskPanel()

    # 无任务初始态：常驻「日志」占位页填满空白，空表格与等待条隐藏
    fresh = ParallelTaskPanel()
    assert fresh.tabs.count() == 1
    assert fresh.tabs.tabText(0) == "日志"
    assert fresh.table.isHidden()
    assert fresh.compact_bar.isHidden()

    def fn(ssh, tctx):
        tctx.log("hello-export-line")

    panel.run_tasks([(s, fn)], "导出测试")
    assert _wait_panel(panel, qapp), "导出测试任务超时"

    target = tmp_path / "out.log"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        staticmethod(lambda *a, **k: (str(target), "")))
    panel.export_btn.click()
    assert target.exists(), "应写出日志文件"
    content = target.read_text(encoding="utf-8")
    assert "hello-export-line" in content
    assert "导出测试" in (panel.title_label.text())

    # 空日志（无任务）：拦截提示，不弹文件选择框、不写文件
    empty = ParallelTaskPanel()
    empty.export_btn.click()
    assert not target.exists() or "hello-export-line" in content


def test_run_tasks_callback_not_reentrant(qapp, fake_ssh):
    """on_finished 未返回期间 finished_all 再次发射时，旧回调不得重入。

    修复前：on_finished 里弹模态框（期间新任务完成并 emit）或启动新任务，
    handler 因 finally 未执行仍在连接列表中，会被二次触发，
    导致「构建完成」等提示连环弹出。
    """
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.gui.widgets.common import ParallelTaskPanel

    s = ServerInfo.create(name="n1", host="127.0.0.1")
    panel = ParallelTaskPanel()
    calls = []

    def fn(ssh, tctx):
        tctx.progress(100, "done")

    def on_finished(all_ok):
        calls.append(all_ok)
        if len(calls) == 1:
            # 模拟回调尚未返回时（如模态框期间）新一轮完成信号的发射
            panel.finished_all.emit(True)

    panel.run_tasks([(s, fn)], "重入保护", on_finished=on_finished)
    assert _wait_panel(panel, qapp), "任务超时"
    qapp.processEvents()
    assert calls == [True]


# ============================================================ 步骤4：环境预检
_PRECHECK_SAMPLE = """[INFO] serving_stack        vllm=0.26.0
[PASS] kernel               5.10.0
        threshold: >= 5.10
[WARN] memory_shm           shm=0.06 GiB
[FAIL] accelerator_driver   -
        no nvidia-smi or npu-smi found
[SKIP] bandwidth            -
Result: FAILED  |  1 pass, 1 warn, 1 fail, 1 skip, 1 info
"""


def test_precheck_page_intercepts_and_labels(qapp, tmp_path):
    """步骤4：未登录/未建容器时拦截；容器名回显；带宽开关控制挂载目录。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    ctx = AppContext(ServerRegistry(tmp_path))
    page = PrecheckPage(ctx)
    page.on_enter()
    assert "未登录" in page.container_label.text()

    # 带宽检查默认开启，挂载目录可用
    assert page.bandwidth_check.isChecked()
    assert page.mount_edit.isEnabled()

    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    page.on_enter()
    assert "未选择" in page.container_label.text()
    page._run()      # 未建容器 -> 提示（自动应答）后返回
    qapp.processEvents()
    assert page.result_table.rowCount() == 0
    page._browse_mount()   # 未建容器时浏览 -> 提示后返回（不弹目录对话框）
    qapp.processEvents()

    ctx.containers = {s.id: "ucm-vllm"}
    page.on_enter()
    # 已选容器：下拉框回显名字，重复的状态提示行隐藏
    assert page.container_combo.currentText() == "ucm-vllm"
    assert page.container_label.isHidden()
    # 带宽开启但未填挂载目录 -> 拦截
    page._run()
    qapp.processEvents()
    assert page.result_table.rowCount() == 0
    # 挂载目录非绝对路径 -> 拦截
    page.mount_edit.setText("relative/path")
    page._run()
    qapp.processEvents()
    assert page.result_table.rowCount() == 0

    # 关闭带宽检查：挂载目录与浏览按钮禁用（已填路径保留），不校验目录
    page.bandwidth_check.setChecked(False)
    qapp.processEvents()
    assert not page.mount_edit.isEnabled()
    assert not page.mount_btn.isEnabled()
    assert page.mount_edit.text() == "relative/path"


def test_precheck_page_explicitly_selects_existing_container(qapp, tmp_path, fake_ssh):
    """步骤4：显式刷新并选择已有容器，预检命令使用所选容器。"""
    import time as _t

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    fake_ssh.add_default(
        r"^docker ps -a",
        stdout="id1\texisting-ucm\tvllm-ascend-ucm:v0.30.0\tUp 2 hours\n"
               "id2\tnew-ucm\tvllm-ascend-ucm:v0.30.0\tUp 1 minute\n")
    fake_ssh.add_default(r"ucm-toolkit run precheck",
                         stdout="[PASS] kernel  5.10.0\n"
                                "Result: PASSED  |  1 pass, 0 warn, 0 fail\n")

    ctx = AppContext(ServerRegistry(tmp_path))
    server = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [server]
    page = PrecheckPage(ctx)
    page.on_enter()
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents()
        _t.sleep(0.05)
    qapp.processEvents()

    assert [page.container_combo.itemText(i)
            for i in range(page.container_combo.count())] == ["existing-ucm", "new-ucm"]
    page.container_combo.setCurrentText("new-ucm")
    assert ctx.containers[server.id] == "new-ucm"
    page.bandwidth_check.setChecked(False)
    page._run()
    assert _wait_panel(page.panel, qapp), "预检任务超时"
    qapp.processEvents()

    cmds = [c.executed_command for inst in fake_ssh.instances for c in inst.channels]
    assert any("docker exec new-ucm ucm-toolkit run precheck" in cmd
               for cmd in cmds)


def test_precheck_page_runs_and_shows_result(qapp, tmp_path, fake_ssh):
    """步骤4：预检执行 + 结果表格逐项展示（含状态着色）+ 临时目录播报。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    fake_ssh.add_default(r"test -d /mnt/kvcache", stdout="")
    fake_ssh.add_default(r"mkdir -p ", stdout="")
    fake_ssh.add_default(r"ucm-toolkit run precheck",
                         stdout=_PRECHECK_SAMPLE, exit_code=1)
    fake_ssh.add_default(r"rm -rf ", stdout="")

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    ctx.containers = {s.id: "ucm-vllm"}
    page = PrecheckPage(ctx)
    page.on_enter()
    page.mount_edit.setText("/mnt/kvcache")
    page._run()
    assert _wait_panel(page.panel, qapp), "预检任务超时"
    qapp.processEvents()

    # 结果表格：5 个检查项 + 宿主机 SMMU 附加项（fake 无 dmesg 脚本 -> SKIP）
    assert page.result_table.rowCount() == 6
    assert page.result_table.item(0, 0).text() == "INFO"
    assert page.result_table.item(1, 0).text() == "PASS"
    assert page.result_table.item(1, 1).text() == "内核版本（kernel）"
    assert page.result_table.item(1, 2).text() == "5.10.0"
    assert page.result_table.item(3, 0).text() == "FAIL"
    assert page.result_table.item(3, 1).text() == "加速器驱动（accelerator_driver）"
    assert page.result_table.item(5, 0).text() == "SKIP"
    assert "SMMU" in page.result_table.item(5, 1).text()
    # 摘要行：FAIL 判定为未通过
    assert "未通过" in page.summary_label.text()
    assert "FAILED" in page.summary_label.text()

    # 默认选中首个 WARN/FAIL 行，详情区立即显示完整内容
    assert page.result_table.currentRow() == 2      # memory_shm（首个 WARN）
    assert "共享内存" in page.detail_view.toPlainText()
    assert "排查建议" in page.detail_view.toPlainText()

    # 点击其他行 -> 详情区联动（kernel：阈值 + 排查建议完整可见）
    page.result_table.setCurrentCell(1, 0)
    qapp.processEvents()
    detail = page.detail_view.toPlainText()
    assert "内核版本" in detail
    assert "threshold: >= 5.10" in detail
    assert "排查建议" in detail and "升级" in detail

    # 命令时序：建子目录 -> precheck --mount-path 子目录 -> 清理
    cmds = [c.executed_command for inst in fake_ssh.instances
            for c in inst.channels]
    precheck_cmd = next(c for c in cmds if "ucm-toolkit run precheck" in c)
    assert "--mount-path" in precheck_cmd
    assert "ucm-precheck-" in precheck_cmd
    rm_cmd = next(c for c in cmds if "rm -rf" in c)
    assert "ucm-precheck-" in rm_cmd
    # 日志播报临时目录路径与清理结果
    log_text = page.panel._logs[page.panel._threads[0]].toPlainText()
    assert "带宽测试临时目录" in log_text and "ucm-precheck-" in log_text
    assert "已清理临时目录" in log_text


def test_precheck_page_bandwidth_disabled_env_only(qapp, tmp_path, fake_ssh):
    """步骤4：关闭带宽检查时无需挂载目录，命令带 --skip-bandwidth。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    fake_ssh.add_default(r"ucm-toolkit run precheck",
                         stdout=_PRECHECK_SAMPLE, exit_code=1)

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    ctx.containers = {s.id: "ucm-vllm"}
    page = PrecheckPage(ctx)
    page.on_enter()
    page.bandwidth_check.setChecked(False)
    qapp.processEvents()
    page._run()
    assert _wait_panel(page.panel, qapp), "预检任务超时"

    cmds = [c.executed_command for inst in fake_ssh.instances
            for c in inst.channels]
    precheck_cmd = next(c for c in cmds if "ucm-toolkit run precheck" in c)
    assert "--skip-bandwidth" in precheck_cmd
    assert "--mount-path" not in precheck_cmd
    assert not any("mkdir -p" in c for c in cmds)


def test_precheck_page_warn_verdict_wording(qapp, tmp_path, fake_ssh):
    """有 WARN 但退出码 0：界面须显示「预检完成（有警告）」而非「预检通过」。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    sample = ("[PASS] kernel  5.10.0\n"
              "[WARN] memory_shm  0.06 GiB\n"
              "Result: PASSED (with warnings)  |  1 pass, 1 warn, 0 fail\n")
    fake_ssh.add_default(r"ucm-toolkit run precheck", stdout=sample, exit_code=0)

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    ctx.containers = {s.id: "ucm-vllm"}
    page = PrecheckPage(ctx)
    page.on_enter()
    page.bandwidth_check.setChecked(False)
    qapp.processEvents()
    page._run()
    assert _wait_panel(page.panel, qapp), "预检任务超时"
    qapp.processEvents()

    text = page.summary_label.text()
    assert "预检完成" in text, f"应为「预检完成」而非「预检通过」: {text}"
    assert "警告" in text and "1 项" in text
    assert "预检通过" not in text
    assert "PASSED (with warnings)" in text, "应附带 Result 汇总行"


def test_precheck_page_pass_verdict_wording(qapp, tmp_path, fake_ssh):
    """全部通过无警告：显示「预检通过」。"""
    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    sample = ("[PASS] kernel  5.10.0\n"
              "Result: PASSED  |  1 pass, 0 warn, 0 fail\n")
    fake_ssh.add_default(r"ucm-toolkit run precheck", stdout=sample, exit_code=0)

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    ctx.containers = {s.id: "ucm-vllm"}
    page = PrecheckPage(ctx)
    page.on_enter()
    page.bandwidth_check.setChecked(False)
    qapp.processEvents()
    page._run()
    assert _wait_panel(page.panel, qapp), "预检任务超时"
    qapp.processEvents()

    assert "预检通过" in page.summary_label.text()
    assert "无警告" in page.summary_label.text()


def test_precheck_config_dialog_flow(qapp, tmp_path, fake_ssh):
    """预检参数配置对话框：加载默认 -> 校验 -> 保存并启用；页面状态联动。"""
    import time as _t

    from ucm_deployer.core.models import ServerInfo
    from ucm_deployer.core.server_registry import ServerRegistry
    from ucm_deployer.gui.state import AppContext
    from ucm_deployer.gui.widgets.precheck_config_dialog import PrecheckConfigDialog
    from ucm_deployer.gui.widgets.precheck_page import PrecheckPage

    defaults_json = '{"kernel_min": "5.10", "bandwidth": {"threshold_gb": 8.0}}'
    # 一次性队列（按调用时序消费）：页面探测(无自定义) -> 对话框探测(无自定义)
    # -> 定位安装位置 -> 读默认 -> 保存写入 -> 页面刷新(自定义已启用)
    fake_ssh.add_default(r"test -f /root/ucm-deploy/precheck.json",
                         exit_code=1, once=True)
    fake_ssh.add_default(r"test -f /root/ucm-deploy/precheck.json",
                         exit_code=1, once=True)
    fake_ssh.add_default(
        r"python3 -c ",
        stdout="/site/ucm_toolkit/tools/precheck/precheck.defaults.json\n",
        once=True)
    fake_ssh.add_default(r"cat /site/", stdout=defaults_json, once=True)
    fake_ssh.add_default(r"mkdir -p /root/ucm-deploy", stdout="", once=True)
    fake_ssh.add_default(r"test -f /root/ucm-deploy/precheck.json",
                         stdout="", once=True)

    ctx = AppContext(ServerRegistry(tmp_path))
    s = ServerInfo.create(name="n1", host="127.0.0.1")
    ctx.selected = [s]
    ctx.containers = {s.id: "ucm-vllm"}

    # 页面进入：探测到无自定义配置 -> 出厂默认
    page = PrecheckPage(ctx)
    page.on_enter()
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents(); _t.sleep(0.05)
    qapp.processEvents()
    assert "出厂默认" in page.config_status_label.text()
    assert page._custom_config is False

    # 打开对话框：自动加载出厂默认（优先自定义，不存在则默认）
    dlg = PrecheckConfigDialog(ctx, "ucm-vllm")
    deadline = _t.time() + 15
    while dlg._quick_tasks and _t.time() < deadline:
        qapp.processEvents(); _t.sleep(0.05)
    qapp.processEvents()
    assert '"kernel_min"' in dlg.editor.toPlainText()
    # 加载成功（"已加载"提示覆盖实时校验文案；语法正确体现为可保存）
    assert "已加载" in dlg.validate_label.text()
    assert "出厂默认" in dlg.validate_label.text()
    assert dlg.save_btn.isEnabled()

    # 修改为非法 JSON -> 校验失败、保存禁用
    dlg.editor.setPlainText("{broken")
    qapp.processEvents()
    assert "语法错误" in dlg.validate_label.text()
    assert not dlg.save_btn.isEnabled()

    # 改回合法并保存 -> 容器收到写入命令
    dlg.editor.setPlainText('{"bandwidth": {"threshold_gb": 4.0}}')
    qapp.processEvents()
    dlg._save()
    deadline = _t.time() + 15
    while dlg._quick_tasks and _t.time() < deadline:
        qapp.processEvents(); _t.sleep(0.05)
    qapp.processEvents()
    cmds = [c.executed_command for inst in fake_ssh.instances
            for c in inst.channels]
    assert any("printf" in c and "/root/ucm-deploy/precheck.json" in c
               and '"threshold_gb": 4.0' in c for c in cmds)

    # 页面状态刷新为自定义已启用
    page._refresh_config_status()
    deadline = _t.time() + 15
    while page._quick_tasks and _t.time() < deadline:
        qapp.processEvents(); _t.sleep(0.05)
    qapp.processEvents()
    assert page._custom_config is True
    assert "自定义配置已启用" in page.config_status_label.text()
