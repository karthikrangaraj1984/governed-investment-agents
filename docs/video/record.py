"""Film each scene of the demo video from the running apps (Playwright with a Chromium-family browser).

    python -m streamlit run app.py --server.port 8599        # with BREAKS_DB pointing at a fresh database
    python -m streamlit run lab_app.py --server.port 8600    # with LAB_DB pointing at a fresh database
    python docs/video/record.py --breaks-db <same path> --lab-db <same path> [--chrome /path/to/chrome]

Writes docs/video/clips/<scene>.webm (or .png for title cards). Scenes are filmed for about as long as their
narration takes at 150 words a minute; build.py then fits each clip to the real voiceover."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]
from scenes import SCENES  # noqa: E402

CLIPS = HERE / "clips"
W, H = 1280, 720
URL = {"breaks": "http://localhost:8599/", "lab": "http://localhost:8600/"}


def seconds(scene) -> float:
    return len(scene["say"].split()) / 2.5 + 1.0


def font(size, serif=False):
    names = (["DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"] if serif else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"])
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def card(scene):
    head, sub = scene["card"]
    im = Image.new("RGB", (W, H), "#FAF9F5")
    d = ImageDraw.Draw(im)
    d.rectangle([0, H - 8, W, H], fill="#257de0")
    d.text((96, 270), head, font=font(58, serif=True), fill="#141413")
    d.text((96, 360), sub, font=font(26), fill="#6F6D66")
    d.text((96, 600), "All data in these demos is synthetic.", font=font(20), fill="#6F6D66")
    im.save(CLIPS / f"{scene['id']}.png")


def goto_page(pg, name):
    pg.get_by_text(name, exact=True).first.click()
    pg.wait_for_timeout(1800)


def scroll_steps(pg, ys, total_ms):
    step = max(800, total_ms // max(1, len(ys)))
    for y in ys:
        pg.mouse.wheel(0, 0)
        pg.evaluate(f"window.scrollTo({{top: {y}, behavior: 'smooth'}}); "
                    f"document.querySelector('section.main, [data-testid=\"stMain\"]')?.scrollTo({{top: {y}, behavior: 'smooth'}})")
        pg.wait_for_timeout(step)


def expander(pg, text):
    return pg.locator('[data-testid="stExpander"]').filter(has_text=text).first


def decide(pg, res_text, who, why, choice="accept"):
    ex = expander(pg, res_text)
    ex.locator("summary").click()
    pg.wait_for_timeout(700)
    ex.get_by_label("Your name").fill(who)
    ex.get_by_text(choice, exact=True).click()
    ex.get_by_label("Rationale").fill(why)
    pg.wait_for_timeout(400)
    ex.get_by_role("button", name="Record decision").click()
    pg.wait_for_timeout(2200)


def film(browser, scene, args):
    total = int(seconds(scene) * 1000)
    ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(CLIPS / "tmp"),
                              record_video_size={"width": W, "height": H})
    pg = ctx.new_page()
    pg.goto(URL[scene["app"]])
    pg.wait_for_timeout(5000)
    lead = 5000  # trimmed off by build.py
    if scene["page"] != "Morning summary" and scene["page"] != "Overview":
        goto_page(pg, scene["page"])
        lead += 1800
    if scene.get("select"):
        pg.locator('[data-testid="stSelectbox"]').first.click()
        pg.wait_for_timeout(500)
        pg.get_by_role("option").filter(has_text=scene["select"]).first.click()
        pg.wait_for_timeout(2500)
    if scene.get("review"):
        from breaks import cases
        conn = cases.connect(args.breaks_db)
        pg.get_by_role("button", name="Propose resolutions from the rules engine").click()
        pg.wait_for_timeout(3000)
        decide(pg, "RES-POS-EQ004", "A. Rao", "Desk confirmed the sell; book it.")
        decide(pg, "RES-POS-EQ004", "A. Rao", "Approving again.")  # refused: same person
        pg.wait_for_timeout(2500)
        pg.reload()
        pg.wait_for_timeout(3500)
        goto_page(pg, "Review")
        decide(pg, "RES-POS-EQ006", "A. Rao", "Looks fine.")       # refused: unexplained
        pg.wait_for_timeout(3000)
        conn.close()
    if scene.get("backtests"):
        from lab import protocol
        pg.get_by_role("button", name="Run in-sample backtest").click()
        pg.wait_for_timeout(6000)
        scroll_steps(pg, [350, 0], 3000)
        conn = protocol.connect(args.lab_db)
        for f in scene["backtests"][1:]:
            protocol.run_backtest(conn, {"features": {f: 1}}, actor="web app")
        conn.close()
        pg.reload()
        pg.wait_for_timeout(4000)
        goto_page(pg, "Backtest")
        scroll_steps(pg, [700], 3000)
    if scene.get("hypotheses"):
        from lab import protocol
        conn = protocol.connect(args.lab_db)
        runs = {list(r["features"])[0]: r["run_id"] for r in protocol.list_runs(conn)}
        protocol.register_hypothesis(conn, "Analyst revisions", runs["revision_breadth"], "+",
                                     "Analysts revise estimates slowly, so prices underreact to revisions.", actor="web app")
        protocol.register_hypothesis(conn, "Web traffic", runs["web_traffic_growth"], "+",
                                     "More web traffic should lead to more sales and earnings surprises.", actor="web app")
        conn.close()
        pg.reload()
        pg.wait_for_timeout(4000)
        goto_page(pg, "Hypotheses")
        for hid in ("HYP-001", "HYP-002"):
            expander(pg, hid).get_by_role("button", name="Test on holdout (once)").click()
            pg.wait_for_timeout(3500)
        ex = expander(pg, "HYP-002")
        ex.locator("summary").click()
        pg.wait_for_timeout(900)
        ex.get_by_label("Your name").fill("A. Rao")
        ex.get_by_text("promote", exact=True).click()
        ex.get_by_label("Rationale").fill("I like the story.")
        ex.get_by_role("button", name="Record decision").click()
        pg.wait_for_timeout(3500)
    if scene.get("scroll"):
        scroll_steps(pg, scene["scroll"], total)
    pg.wait_for_timeout(1500)
    video = pg.video
    ctx.close()
    src = Path(video.path())
    dst = CLIPS / f"{scene['id']}.webm"
    shutil.move(src, dst)
    (CLIPS / f"{scene['id']}.lead").write_text(str(lead / 1000))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chrome"))
    ap.add_argument("--breaks-db", required=True)
    ap.add_argument("--lab-db", required=True)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args(argv)
    CLIPS.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, args=["--no-sandbox"]) if args.chrome \
            else p.chromium.launch()
        for s in SCENES:
            if args.only and s["id"] not in args.only:
                continue
            print("filming", s["id"], flush=True)
            if "card" in s:
                card(s)
            else:
                film(browser, s, args)
        browser.close()
    shutil.rmtree(CLIPS / "tmp", ignore_errors=True)


if __name__ == "__main__":
    main()
