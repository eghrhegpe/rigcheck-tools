# AI生成
"""UI-01…UI-06：Selection Mode 的真实点击回放（Playwright + Chromium）

    python3 testrun.py tests/part_viewer/test_selection_interaction.py

为什么不用「直接调 add_face()」：那只能证明集合逻辑，测不到拾取、坐标变换、事件与渲染之间的链路。
这里用真实鼠标事件 + 固定视口/相机/夹具坐标，断言页面状态钩子 `window.__gsd`（只读）。

夹具 `fixtures/selection_p0/fixture.json` 的坐标由页面自身的 `__gsd.pickClient` 网格扫描产生，
不是目测；同时记录源 SHA 与候选版本，SHA 不符直接判夹具过期（防「换个模型还点同一点」）。
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools" / "part"))

FIXTURE = HERE / "fixtures" / "selection_p0" / "fixture.json"
CHROME = "/usr/local/bin/chromium"


def build_page():
    """用当前代码现场生成审查页，避免测到过期 HTML。"""
    import part_viewer as PV
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rec = REPO / "reports/part/reconciled/蕾娜_当地服饰_v3.json"
    out = Path(tempfile.mkdtemp()) / "viewer.html"
    PV.main([str(REPO.parent / fx["asset"]), "--reconciled", str(rec), "--html", str(out)])
    return out


def sha_file(p):
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run_once(page, fx, url):
    """一轮完整交互；返回断言用到的中间值，便于失败时定位。"""
    page.goto(url)
    page.wait_for_function("window.__gsd && window.__gsd.mode() === 'region'")
    page.click(f"#views button:has-text('{fx['camera']['view_button']}')")
    A, B = fx["screen"]["A"], fx["screen"]["B"]
    fa, fb = fx["expected_face_ids"]["click_a"], fx["expected_face_ids"]["click_b"]

    # UI-06 前置：Review 模式点一下仍有面号（回归）
    page.mouse.click(*A)
    panel = page.inner_text("#info")
    assert "原始面号" in panel, "Review 模式点击后面板没有面号"
    assert page.evaluate("window.__gsd.mode()") == "region"

    # 进入选择模式
    page.click("button[data-k='select']")
    assert page.evaluate("window.__gsd.mode()") == "select"

    # UI-01 单击 A
    page.mouse.click(*A)
    assert page.evaluate("window.__gsd.selection()") == [fa]

    # UI-02 Shift 加选 B
    page.keyboard.down("Shift")
    page.mouse.click(*B)
    page.keyboard.up("Shift")
    assert page.evaluate("window.__gsd.selection()") == sorted([fa, fb])

    # UI-03 Alt 减选 B
    page.keyboard.down("Alt")
    page.mouse.click(*B)
    page.keyboard.up("Alt")
    assert page.evaluate("window.__gsd.selection()") == [fa]

    # UI-04 只看选中：可见面集 = 选中集
    page.click("#ovhide")
    assert set(page.evaluate("window.__gsd.visibleFaces()")) == {fa}
    page.click("#ovhide")   # 还原
    assert len(page.evaluate("window.__gsd.visibleFaces()")) > 1

    # 空白点击：不得残留或误加（放在隔离测试之后：空点会清空面板，按钮随面板消失）
    page.mouse.click(*fx["screen"]["empty"])
    assert page.evaluate("window.__gsd.selection()") == [fa], "点空白后选择被改动"

    # UI-05 Esc：清空并退出
    page.keyboard.press("Escape")
    assert page.evaluate("window.__gsd.selection()") == []
    assert page.evaluate("window.__gsd.mode()") == "region"
    return True


def test_selection_interaction():
    from playwright.sync_api import sync_playwright

    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    obj = REPO.parent / fx["asset"]
    assert obj.exists(), f"夹具资产不存在：{obj}"
    assert sha_file(obj) == fx["source_sha256"], "夹具与资产 SHA 不符（夹具已过期）"

    html = build_page()
    url = "file://" + str(html)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = browser.new_page(viewport=fx["viewport"], device_scale_factor=fx["viewport"]["device_scale_factor"])
        page.set_default_timeout(20000)
        runs = 0
        for _ in range(10):      # 连续 10 次，判稳定性
            run_once(page, fx, url)
            runs += 1
        browser.close()
    assert runs == 10


if __name__ == "__main__":
    test_selection_interaction()
    print("[UI] 10 轮交互回放全部通过")