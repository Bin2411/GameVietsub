"""Dòng lệnh: python -m vietsub <lệnh>

  list                         liệt kê game Steam đã cài
  scan <tên|appid|thư mục>     nhận diện engine, đếm chuỗi, kiểm tra font
  estimate <game>              ước tính chi phí dịch
  translate <game> [--budget 2] [--yes] [--batch]   dịch và ghi file (có sao lưu)
  restore <game>               khôi phục file gốc
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_settings
from .pipeline import Pipeline
from .steam import Game, fetch_store_info, find_steam_root, list_games


def _find_game(q: str, settings) -> Game:
    p = Path(q)
    if p.is_dir():
        return Game(name=p.name, path=p, source="manual")
    games = list_games(find_steam_root(settings.custom_steam_path), settings.extra_library_paths)
    for g in games:
        if g.appid == q or g.name.lower() == q.lower():
            return g
    matches = [g for g in games if q.lower() in g.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        sys.exit("Có nhiều game khớp: " + ", ".join(g.name for g in matches))
    sys.exit(f"Không tìm thấy game: {q}")


def main(argv=None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="vietsub", description="Việt hóa game Steam bằng Claude API")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for c in ("scan", "estimate", "translate", "restore"):
        sp = sub.add_parser(c)
        sp.add_argument("game")
        if c == "translate":
            sp.add_argument("--budget", type=float)
            sp.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
            sp.add_argument("--batch", action="store_true", help="dùng Batch API (rẻ 50%%, chậm)")
    a = ap.parse_args(argv)
    s = load_settings()

    if a.cmd == "list":
        root = find_steam_root(s.custom_steam_path)
        print(f"Steam: {root or 'không tìm thấy'}")
        for g in list_games(root, s.extra_library_paths):
            print(f"{g.appid:>8}  {g.name}  ->  {g.path}")
        return

    g = _find_game(a.game, s)
    genres = desc = ""
    if s.fetch_steam_genre and g.appid and a.cmd in ("estimate", "translate"):
        info = fetch_store_info(g.appid)
        genres, desc = ", ".join(info.get("genres", [])), info.get("short_description", "")
    if a.cmd == "translate":
        if a.budget is not None:
            s.budget_usd = a.budget
        if a.batch:
            s.batch_api = True
    pl = Pipeline(g.name, g.path, g.key, s, genres=genres, description=desc)
    if a.cmd == "restore":
        pl.restore()
        return
    info, units = pl.scan()
    if a.cmd == "scan":
        pl.check_fonts(info)
        return
    plan = pl.plan(info, units)
    e = plan.estimate
    print(f"Ước tính: {e.items} chuỗi, ~{e.input_tokens:,} token vào, ~{e.output_tokens:,} token ra, ~${e.usd:.2f}")
    for m, c in e.by_model.items():
        print(f"   {m}: ~${c:.2f}")
    print(f"Trần chi phí: ${s.budget_usd:.2f}")
    if a.cmd == "estimate":
        return
    if not a.yes and input("Tiếp tục dịch? [y/N] ").strip().lower() not in ("y", "yes", "c", "co", "có"):
        return
    rep = pl.translate(plan)
    rep = pl.apply(plan, rep)
    print(f"Xong: dịch {rep.translated} chuỗi, lỗi {rep.failed}, chưa dịch do trần chi phí {rep.skipped_budget}, "
          f"ghi {rep.files_written} file, tốn ${rep.spent_usd:.4f}.")


if __name__ == "__main__":
    main()
