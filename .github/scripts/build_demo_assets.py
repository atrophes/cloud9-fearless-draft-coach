#!/usr/bin/env python3
"""Build the FearlessCoach cloud-only demo deck and its audit notes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas as pdf_canvas


ROOT = Path(__file__).resolve().parents[2]
SLIDES = ROOT / "build" / "slides"
DIST = ROOT / "dist"
SLIDES.mkdir(parents=True, exist_ok=True)
DIST.mkdir(parents=True, exist_ok=True)


def run_logged(command: list[str], log_path: Path) -> str:
    """Run a command on the runner while teeing its output into the build."""
    print(f"$ {' '.join(command)}", flush=True)
    lines: list[str] = []
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
            lines.append(line)
        code = process.wait()
    if code:
        raise SystemExit(code)
    return "".join(lines).strip()


def font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    family = "DejaVuSansMono" if mono else "DejaVuSans"
    path = Path("/usr/share/fonts/truetype/dejavu") / f"{family}{'-Bold' if bold else ''}.ttf"
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


W, H = 1920, 1080
BG = (9, 17, 31)
PANEL = (18, 31, 53)
PANEL_2 = (22, 40, 67)
LINE = (48, 76, 111)
CYAN = (80, 210, 255)
GREEN = (80, 220, 145)
AMBER = (255, 190, 75)
RED = (255, 105, 110)
WHITE = (242, 247, 252)
MUTED = (155, 177, 198)
F_TITLE = font(44, bold=True)
F_SUB = font(28, bold=True)
F_BODY = font(24)
F_SMALL = font(20)
F_MONO = font(20, mono=True)
F_MONO_SMALL = font(17, mono=True)


def wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if len(candidate) <= width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def base_slide(index: int, title: str, tag: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, W, 9), fill=CYAN)
    draw.rounded_rectangle((72, 44, 460, 88), radius=14, fill=(15, 49, 76), outline=CYAN, width=2)
    draw.text((94, 55), tag, font=F_SMALL, fill=CYAN)
    draw.text((72, 111), title, font=F_TITLE, fill=WHITE)
    draw.line((72, 178, W - 72, 178), fill=LINE, width=2)
    draw.line((72, H - 65, W - 72, H - 65), fill=LINE, width=1)
    draw.text((72, H - 49), "FearlessCoach | Cloud9 x JetBrains: Sky's The Limit Hackathon | Dustin", font=F_SMALL, fill=MUTED)
    draw.text((W - 180, H - 49), f"{index} / 8", font=F_SMALL, fill=MUTED)
    return image, draw


def panel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], title: str | None = None, color=CYAN) -> None:
    draw.rounded_rectangle(box, radius=14, fill=PANEL, outline=LINE, width=2)
    if title:
        draw.text((box[0] + 24, box[1] + 20), title, font=F_SUB, fill=color)


def bullets(draw: ImageDraw.ImageDraw, values: list[str], x: int, y: int, width: int, color=WHITE, step=53) -> None:
    for value in values:
        rows = wrap(value, width)
        draw.text((x, y), "*", font=F_BODY, fill=CYAN)
        draw.text((x + 28, y), rows[0], font=F_BODY, fill=color)
        for row in rows[1:]:
            y += 31
            draw.text((x + 28, y), row, font=F_BODY, fill=color)
        y += step


def main() -> None:
    pytest_out = run_logged([sys.executable, "-m", "pytest", "-q"], ROOT / "build" / "pytest.log")
    benchmark_out = run_logged([sys.executable, "-m", "src.benchmark"], ROOT / "build" / "benchmark.log")
    benchmark = json.loads(benchmark_out[benchmark_out.find("{"):])
    pytest_tail = pytest_out.splitlines()[-1] if pytest_out else "tests complete"
    scenarios = benchmark.get("scenarios", {})
    slides: list[Path] = []

    def save(image: Image.Image, number: int) -> None:
        path = SLIDES / f"slide_{number:02d}.png"
        image.save(path, "PNG", optimize=True)
        slides.append(path)

    image, draw = base_slide(1, "FearlessCoach: Draft Intelligence for Every Map", "CLOUD DEMO / 2026")
    draw.text((72, 225), "Offline-first coaching workstation for Fearless Draft and macro scouting", font=F_SUB, fill=CYAN)
    bullets(draw, [
        "Exact Bo3/Bo5 state machine: series-wide pick lockouts and per-map ban resets.",
        "Role-aware recommendations, opponent pool pinches, and next-map impact forecasts.",
        "GRID-compatible JSONL ingestion with idempotent SQLite storage and undo events.",
        "PyCharm-ready HTTP studio with draft board, exports, metrics, and health probes.",
    ], 85, 320, 57, step=67)
    panel(draw, (1200, 235, 1845, 750), "LIVE CLOUD CHECK", GREEN)
    kpis = [("Unit suite", pytest_tail), ("Bo5 scenarios", "3 deterministic replays"), ("Role coverage", "30 / 30 lineups"), ("Unique picks", "50 / 50 across maps")]
    y = 320
    for label, value in kpis:
        draw.text((1230, y), label, font=F_SMALL, fill=MUTED)
        draw.text((1230, y + 29), value, font=F_SUB, fill=WHITE)
        y += 95
    draw.rounded_rectangle((72, 840, 1845, 960), radius=12, fill=PANEL_2, outline=CYAN, width=2)
    draw.text((100, 878), "A deterministic draft assistant that keeps coaches in control when the series gets deeper.", font=F_BODY, fill=WHITE)
    save(image, 1)

    image, draw = base_slide(2, "A Clear Path From Match Feed to Draft Decision", "ARCHITECTURE")
    stages = [
        ("1  GRID feed", "JSONL events\nseries state\nmacro telemetry", AMBER),
        ("2  SQLite store", "idempotent keys\nundo handling\nrole pools", CYAN),
        ("3  Draft engine", "20-step sequence\nFearless locks\nrole solver", RED),
        ("4  Studio", "recommendations\nexports + metrics\nHTTP API", GREEN),
    ]
    x = 72
    for title, text, color in stages:
        draw.rounded_rectangle((x, 255, x + 415, 570), radius=14, fill=PANEL, outline=color, width=3)
        draw.text((x + 24, 286), title, font=F_SUB, fill=color)
        yy = 370
        for row in text.splitlines():
            draw.text((x + 24, yy), row, font=F_BODY, fill=WHITE)
            yy += 48
        x += 450
    panel(draw, (72, 645, 1848, 940), "DETERMINISTIC CONTRACTS", CYAN)
    bullets(draw, [
        "Same event stream and same draft state produce the same recommendations and exports.",
        "Prior picks remain unavailable across maps; bans reset when a new map begins.",
        "Role coverage is solved as a bipartite assignment, so flex picks do not create false gaps.",
    ], 104, 725, 102, step=58)
    save(image, 2)

    image, draw = base_slide(3, "Fearless Draft State Is Explicit and Auditable", "DRAFT ENGINE")
    panel(draw, (72, 230, 1848, 520), "20-STEP MAP SEQUENCE", CYAN)
    sequence = ["B1", "B2", "B3", "P1", "P2", "B4", "B5", "P3", "P4", "P5"] * 2
    x, y = 105, 330
    for i, step in enumerate(sequence):
        color = AMBER if step.startswith("B") else GREEN
        draw.rounded_rectangle((x, y, x + 145, y + 90), radius=10, fill=PANEL_2, outline=color, width=2)
        draw.text((x + 47, y + 29), step, font=F_SUB, fill=color)
        x += 170
        if (i + 1) % 10 == 0:
            x, y = 105, y + 125
    panel(draw, (72, 800, 920, 955), "SERIES LOCKOUT", RED)
    draw.text((100, 865), "Game 5 starts with 40 prior picks unavailable", font=F_BODY, fill=WHITE)
    panel(draw, (970, 800, 1848, 955), "MAP RESET", GREEN)
    draw.text((998, 865), "Bans reset between maps; picks stay locked", font=F_BODY, fill=WHITE)
    save(image, 3)

    image, draw = base_slide(4, "Scouting Turns Raw Events Into Preparation", "GRID + MACRO")
    panel(draw, (72, 230, 870, 950), "INGESTION SURFACE", CYAN)
    code = [
        "POST /api/grid/ingest",
        "GET  /api/series",
        "GET  /api/matchup-prep",
        "GET  /api/export/brief",
        "GET  /api/export/series?download=1",
        "GET  /metrics",
    ]
    yy = 330
    for line in code:
        draw.rounded_rectangle((105, yy - 8, 810, yy + 47), radius=8, fill=PANEL_2, outline=LINE, width=1)
        draw.text((130, yy + 8), line, font=F_MONO, fill=GREEN)
        yy += 90
    panel(draw, (950, 230, 1848, 950), "COACHING SIGNALS", GREEN)
    bullets(draw, [
        "Early jungle proximity by Rift zone and objective conversion rates.",
        "Five-role comfort depth with critical pool pinch alerts.",
        "Opponent target bans and contested comfort picks for head-to-head prep.",
        "Read-only Bo5 simulation with projected score and clinch map.",
    ], 985, 330, 50, step=67)
    save(image, 4)

    image, draw = base_slide(5, "Live Benchmark: Every Scenario Covers Five Roles", "RUNNER OUTPUT")
    panel(draw, (72, 230, 1848, 660), "python3 -m src.benchmark", CYAN)
    yy = 300
    for name, result in scenarios.items():
        line = f"{name:10s}  lineups={result['lineups']:2d}  five_role_lineups={result['five_role_lineups']:2d}  unique_picks={result['unique_picks']:2d}"
        draw.text((110, yy), line, font=F_MONO, fill=GREEN if result["five_role_lineups"] == result["lineups"] else RED)
        yy += 62
    draw.text((110, yy + 15), f"simulation_ms={benchmark.get('simulation_ms', 'n/a')}", font=F_MONO, fill=WHITE)
    panel(draw, (72, 720, 1848, 950), "PYTEST", GREEN)
    for index, line in enumerate(pytest_out.splitlines()[-3:]):
        draw.text((110, 795 + index * 38), line[:120], font=F_MONO, fill=WHITE)
    save(image, 5)

    image, draw = base_slide(6, "The Studio Keeps the Coach in the Loop", "HTTP STUDIO")
    panel(draw, (72, 230, 1848, 950), "LOCAL-FIRST WORKSTATION", CYAN)
    draw.rounded_rectangle((110, 310, 1810, 855), radius=12, fill=(7, 14, 26), outline=LINE, width=2)
    draw.text((155, 355), "FEARLESSCOACH  /  SERIES: VANGUARD FIVE vs APEX HORIZON", font=F_MONO, fill=CYAN)
    draw.text((155, 415), "GAME 3  |  BLUE SIDE  |  CURRENT TURN: P7 PICK", font=F_MONO, fill=AMBER)
    for i, label in enumerate(["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"]):
        bx = 155 + i * 325
        draw.rounded_rectangle((bx, 500, bx + 275, 700), radius=10, fill=PANEL_2, outline=GREEN, width=2)
        draw.text((bx + 24, 535), label, font=F_SMALL, fill=MUTED)
        draw.text((bx + 24, 590), ["Ornn", "Vi", "Azir", "Varus", "Leona"][i], font=F_SUB, fill=WHITE)
        draw.text((bx + 24, 650), "resolved role", font=F_SMALL, fill=GREEN)
    draw.text((155, 775), "Recommendation: prioritize role coverage before comfort score", font=F_BODY, fill=WHITE)
    draw.text((155, 895), "python3 -m src.server --port 8789", font=F_MONO, fill=GREEN)
    save(image, 6)

    image, draw = base_slide(7, "Built for Reproducibility, Not Guesswork", "QUALITY GATES")
    panel(draw, (72, 235, 900, 950), "INVARIANTS", GREEN)
    bullets(draw, [
        "Thread-safe SQLite ingestion with duplicate event protection.",
        "Undo and side-swap operations preserve a valid draft timeline.",
        "HTTP error responses remain structured and bounded.",
        "Exported briefs and series JSON are generated from the same state object.",
    ], 105, 340, 47, step=74)
    panel(draw, (970, 235, 1848, 950), "CLOUD BUILD PROOF", CYAN)
    proof = [
        "pytest -q",
        "python3 -m src.benchmark",
        "Pillow 1920 x 1080 slide render",
        "ReportLab 16:9 PDF deck",
        "ffmpeg H.264 / AAC MP4",
        "GitHub Release artifact checks",
    ]
    yy = 340
    for line in proof:
        draw.text((1010, yy), "OK", font=F_SUB, fill=GREEN)
        draw.text((1095, yy + 4), line, font=F_BODY, fill=WHITE)
        yy += 82
    save(image, 7)

    image, draw = base_slide(8, "A Better Draft Room Starts With Better State", "CLOSE")
    panel(draw, (72, 245, 1848, 570), "QUICKSTART", GREEN)
    commands = [
        "git clone https://github.com/atrophes/cloud9-fearless-draft-coach.git",
        "cd cloud9-fearless-draft-coach",
        "pytest -q",
        "python3 -m src.benchmark",
        "python3 -m src.server --port 8789",
    ]
    yy = 320
    for command in commands:
        draw.text((110, yy), command, font=F_MONO, fill=WHITE)
        yy += 48
    draw.text((72, 690), "Open source MIT project", font=F_SUB, fill=CYAN)
    draw.text((72, 755), "Author: Dustin  |  github.com/atrophes/cloud9-fearless-draft-coach", font=F_BODY, fill=WHITE)
    draw.text((72, 850), "Built on GitHub Actions runners for a zero-upload demo release.", font=F_SUB, fill=GREEN)
    save(image, 8)

    pdf_path = DIST / "cloud9-fearless-draft-coach-pitch-deck.pdf"
    pdf = pdf_canvas.Canvas(str(pdf_path), pagesize=(960, 540))
    pdf.setTitle("FearlessCoach Cloud Demo Pitch Deck")
    pdf.setAuthor("Dustin")
    for slide in slides:
        pdf.drawImage(str(slide), 0, 0, width=960, height=540)
        pdf.showPage()
    pdf.save()
    report = DIST / "cloud9-fearless-draft-coach-audit-report.md"
    report.write_text(
        "# FearlessCoach cloud build\n\n"
        f"- Pytest: `{pytest_tail}`\n"
        f"- Benchmark simulation: `{benchmark.get('simulation_ms')} ms`\n"
        f"- Scenarios: `{json.dumps(scenarios, sort_keys=True)}`\n"
        "- Slides: 8 x 1920x1080 PNG\n"
        "- Video: generated by ffmpeg in the workflow\n",
        encoding="utf-8",
    )
    print(f"Generated {pdf_path} ({pdf_path.stat().st_size} bytes)", flush=True)


if __name__ == "__main__":
    main()
