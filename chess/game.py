"""Community chess for the GitHub profile README.

Anyone can play: clicking a move link opens a pre-filled issue titled
    chess|move|<uci>|<ply>
The `chess` workflow runs this script, which validates and plays the move,
redraws the board, records who played it, and rewrites the README section
between <!-- CHESS:START --> and <!-- CHESS:END -->.

Usage
    python chess/game.py --init        # create/refresh state, board and README section
    python chess/game.py               # play the move from $ISSUE_TITLE by $ISSUE_USER (GitHub Actions)
"""
import base64
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

import chess
import chess.pgn
import chess.svg

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "chess"
STATE = HERE / "state.json"
BOARDS = HERE / "boards"
GAMES = HERE / "games"
README = ROOT / "README.md"
FONT = HERE / "assets" / "jetbrains-mono-subset.woff2"

REPO = os.environ.get("GITHUB_REPOSITORY", "rooshikeshbhatt/rooshikeshbhatt")
OWNER = os.environ.get("REPO_OWNER", REPO.split("/")[0])
START, END = "<!-- CHESS:START -->", "<!-- CHESS:END -->"
MOVE_RE = re.compile(r"(?:^|\s)chess\|move\|([a-h][1-8][a-h][1-8][qrbn]?)\|(\d{1,5})$")
USER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")

PIECE_NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
               chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
PIECE_GLYPH = {chess.PAWN: "♟", chess.KNIGHT: "♞", chess.BISHOP: "♝",
               chess.ROOK: "♜", chess.QUEEN: "♛", chess.KING: "♚"}
PROMO = {"q": "queen", "r": "rook", "b": "bishop", "n": "knight"}

# palette (matches the profile)
BG, LINE, TEXT, G, G2, DIM, AMBER = "#0a0f0b", "#1f3a27", "#d6f5de", "#00ff41", "#8dffad", "#6f9f7c", "#ffb000"


# ---------------------------------------------------------------------------- state
def new_state(game_no=1, history=None, players=None):
    return {"game": game_no, "fen": chess.STARTING_FEN, "moves": [],
            "players": players or {}, "history": history or []}


def load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return new_state()


def save(state):
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def board_of(state):
    b = chess.Board()
    for m in state["moves"]:
        b.push_uci(m["uci"])
    return b


# ---------------------------------------------------------------------------- board image
# 16x16 pixel sprites (retro computer-chess style), drawn as shapes so they look the same everywhere
SPRITES = {
    chess.PAWN: [
        "................", "................", "................", "......####......", ".....######.....",
        ".....######.....", "......####......", ".....######.....", "......####......", "......####......",
        ".....######.....", "....########....", "...##########...", "...##########...", "................", "................"],
    chess.ROOK: [
        "................", "................", "...##.####.##...", "...##.####.##...", "...##########...",
        "....########....", ".....######.....", ".....######.....", ".....######.....", ".....######.....",
        ".....######.....", "....########....", "...##########...", "...##########...", "................", "................"],
    chess.KNIGHT: [
        "................", "................", "......##........", ".....#####......", "....#######.....",
        "...####.####....", "...#########....", "..##########....", "..###..######...", ".......######...",
        "......#######...", ".....########...", "...##########...", "...##########...", "................", "................"],
    chess.BISHOP: [
        "................", ".......##.......", "......####......", ".....##.###.....", ".....#.####.....",
        ".....######.....", "......####......", ".....######.....", "......####......", "......####......",
        ".....######.....", "....########....", "...##########...", "...##########...", "................", "................"],
    chess.QUEEN: [
        "................", "..#....##....#..", "..#....##....#..", "..##..####..##..", "..############..",
        "...##########...", "....########....", ".....######.....", ".....######.....", ".....######.....",
        "....########....", "...##########...", "..############..", "..############..", "................", "................"],
    chess.KING: [
        "................", ".......##.......", "......####......", ".......##.......", "....########....",
        "...##########...", "...##########...", "....########....", ".....######.....", ".....######.....",
        "....########....", "...##########...", "..############..", "..############..", "................", "................"],
}
for _rows in SPRITES.values():
    assert len(_rows) == 16 and all(len(r) == 16 for r in _rows)

SQ = 52                      # square size
PX = 3                       # sprite pixel size (16 * 3 = 48)
WHITE_FILL, BLACK_FILL = "#eafff0", AMBER
LIGHT_SQ, DARK_SQ, GRID = "#163d22", "#0c2414", "#2b6a3d"


def sprite_path(rows, ox, oy, px=PX):
    d = []
    for r, row in enumerate(rows):
        c = 0
        while c < 16:
            if row[c] == "#":
                start = c
                while c < 16 and row[c] == "#":
                    c += 1
                d.append(f"M{ox + start * px} {oy + r * px}h{(c - start) * px}v{px}h-{(c - start) * px}z")
            else:
                c += 1
    return "".join(d)


def _font(name):
    f = HERE / "assets" / name
    return base64.b64encode(f.read_bytes()).decode() if f.exists() else ""


def render_board(state):
    board = board_of(state)
    last = board.peek() if board.move_stack else None
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    W, H = 520, 676
    bx, by = 58, 86                                   # board origin
    parts = []
    # squares + terminal grid
    for rank in range(8):
        for file in range(8):
            x, y = bx + file * SQ, by + (7 - rank) * SQ
            light = (rank + file) % 2 == 1
            parts.append(f'<rect x="{x}" y="{y}" width="{SQ}" height="{SQ}" fill="{LIGHT_SQ if light else DARK_SQ}"/>')
    for i in range(9):
        parts.append(f'<line x1="{bx + i*SQ}" y1="{by}" x2="{bx + i*SQ}" y2="{by + 8*SQ}" stroke="{GRID}"/>')
        parts.append(f'<line x1="{bx}" y1="{by + i*SQ}" x2="{bx + 8*SQ}" y2="{by + i*SQ}" stroke="{GRID}"/>')
    # last move: tinted squares + terminal-style corner brackets
    if last:
        for sq in (last.from_square, last.to_square):
            x, y = bx + chess.square_file(sq) * SQ, by + (7 - chess.square_rank(sq)) * SQ
            k = 12
            parts.append(f'<rect x="{x+1}" y="{y+1}" width="{SQ-2}" height="{SQ-2}" fill="{G}" fill-opacity=".14"/>')
            parts.append(f'<path d="M{x+3} {y+3+k}v-{k}h{k} M{x+SQ-3-k} {y+3}h{k}v{k} M{x+SQ-3} {y+SQ-3-k}v{k}h-{k} '
                         f'M{x+3+k} {y+SQ-3}h-{k}v-{k}" fill="none" stroke="{G}" stroke-width="2"/>')
    # check: blinking red frame on the king
    if board.is_check():
        ks = board.king(board.turn)
        x, y = bx + chess.square_file(ks) * SQ, by + (7 - chess.square_rank(ks)) * SQ
        parts.append(f'<rect x="{x+2}" y="{y+2}" width="{SQ-4}" height="{SQ-4}" fill="#ff5f6d" fill-opacity=".18" stroke="#ff5f6d" stroke-width="2">'
                     f'<animate attributeName="opacity" values="1;.25" keyTimes="0;.5" calcMode="discrete" dur="1s" repeatCount="indefinite"/></rect>')
    # pieces (dark outline first, then fill)
    for sq, piece in board.piece_map().items():
        x = bx + chess.square_file(sq) * SQ + (SQ - 16 * PX) // 2
        y = by + (7 - chess.square_rank(sq)) * SQ + (SQ - 16 * PX) // 2
        rows = SPRITES[piece.piece_type]
        fill = WHITE_FILL if piece.color == chess.WHITE else BLACK_FILL
        outline = "".join(sprite_path(rows, x + dx, y + dy) for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)))
        parts.append(f'<path d="{outline}" fill="#020603"/>')
        parts.append(f'<path d="{sprite_path(rows, x, y)}" fill="{fill}"/>')
    # coordinates
    for i in range(8):
        f = "abcdefgh"[i]
        parts.append(f'<text class="p" x="{bx + i*SQ + SQ/2}" y="{by + 8*SQ + 24}" font-size="22" fill="{DIM}" text-anchor="middle">{f}</text>')
        parts.append(f'<text class="p" x="{bx - 18}" y="{by + (7-i)*SQ + SQ/2 + 7}" font-size="22" fill="{DIM}" text-anchor="middle">{i+1}</text>')

    side = "WHITE" if board.turn == chess.WHITE else "BLACK"
    pieces_word = "the light pieces" if board.turn == chess.WHITE else "the amber pieces"
    status = f"{side} to move · move {board.fullmove_number}" + ("  · CHECK!" if board.is_check() else "")
    lastline = "no moves yet. you could be first!"
    if state["moves"]:
        m = state["moves"][-1]
        lastline = f"last: {move_label(m['ply'], m['san'])} by @{m['user']}"
    sy = by + 8 * SQ + 62
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t">
  <title id="t">Community chess, game #{state['game']}: {esc(status)}. {esc(lastline)}</title>
  <!-- fonts: JetBrains Mono and VT323, SIL OFL 1.1 (see chess/assets) -->
  <style>
    @font-face {{ font-family: "M"; src: url(data:font/woff2;base64,{_font('jetbrains-mono-subset.woff2')}) format("woff2"); }}
    @font-face {{ font-family: "P"; src: url(data:font/woff2;base64,{_font('vt323-subset.woff2')}) format("woff2"); }}
    text {{ font-family: "M", ui-monospace, Menlo, Consolas, monospace; }}
    .p {{ font-family: "P", "VT323", ui-monospace, monospace; }}
  </style>
  <defs><clipPath id="fr"><rect width="{W}" height="{H}" rx="12"/></clipPath>
    <pattern id="sl" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="1" fill="#000" opacity=".16"/></pattern></defs>
  <g clip-path="url(#fr)">
    <rect width="{W}" height="{H}" fill="{BG}"/>
    <rect width="{W}" height="30" fill="#121a15"/><rect y="29" width="{W}" height="1" fill="{LINE}"/>
    <circle cx="18" cy="15" r="5" fill="#ff5f6d" opacity=".85"/><circle cx="36" cy="15" r="5" fill="{AMBER}" opacity=".85"/><circle cx="54" cy="15" r="5" fill="{G}" opacity=".7"/>
    <text x="72" y="20" font-size="13" fill="{DIM}">rb@mainframe: ~/chess  ·  game #{state['game']}</text>
    <text x="22" y="60" font-size="15" fill="{G2}">rb@mainframe<tspan fill="{DIM}">:</tspan><tspan fill="{G}">~$</tspan><tspan fill="{TEXT}"> ./chess --board</tspan></text>
    {''.join(parts)}
    <rect x="{bx}" y="{by}" width="{8*SQ}" height="{8*SQ}" fill="url(#sl)"/>
    <text class="p" x="22" y="{sy}" font-size="26" fill="{AMBER}">&gt; {esc(status)}</text>
    <text x="22" y="{sy+26}" font-size="14" fill="{TEXT}">  you play {esc(pieces_word)}. pick a move below the board.</text>
    <text x="22" y="{sy+50}" font-size="14" fill="{DIM}">  {esc(lastline)}</text>
    <text x="22" y="{sy+80}" font-size="16" fill="{G}">move&gt;</text>
    <rect x="{22 + 6*0.6*16 + 8}" y="{sy+66}" width="10" height="18" fill="{G}">
      <animate attributeName="opacity" values="1;0" keyTimes="0;.5" calcMode="discrete" dur="1s" repeatCount="indefinite"/></rect>
  </g>
  <rect x=".75" y=".75" width="{W-1.5}" height="{H-1.5}" rx="12" fill="none" stroke="{LINE}" stroke-width="1.5"/>
</svg>
"""
    BOARDS.mkdir(parents=True, exist_ok=True)
    name = f"board-{state['game']}-{len(state['moves'])}.svg"   # new name every move => no stale cached image
    for old in BOARDS.glob("board-*.svg"):
        if old.name != name:
            old.unlink()
    (BOARDS / name).write_text(svg)
    return f"chess/boards/{name}"


# ---------------------------------------------------------------------------- README section
def issue_link(title, body):
    return f"https://github.com/{REPO}/issues/new?title={quote(title, safe='')}&body={quote(body, safe='')}"


def describe(board, mv):
    """Plain-English description of a move, e.g. 'knight b1 to c3'."""
    if board.is_castling(mv):
        return "king castles " + ("short (kingside)" if chess.square_file(mv.to_square) == 6 else "long (queenside)")
    piece = PIECE_NAMES[board.piece_type_at(mv.from_square)]
    text = f"{piece} {chess.square_name(mv.from_square)} to {chess.square_name(mv.to_square)}"
    if board.is_capture(mv):
        text += ", capturing"
    if mv.promotion:
        text += f", becomes a {PROMO[chess.piece_symbol(mv.promotion)]}"
    return text


def move_issue(board, mv, ply):
    san = board.san(mv)
    side = "White" if board.turn == chess.WHITE else "Black"
    title = f"♟ Play {san} · chess|move|{mv.uci()}|{ply}"
    body = (f"## ♟ You're playing **{san}** for {side} ({describe(board, mv)})\n\n"
            "### ✅ Last step: click the green **Create** button\n"
            "It's at the bottom right of this page. On some accounts it says **Submit new issue**.\n\n"
            "Please don't change the title. It tells the bot which move to play.\n\n"
            "🤖 About a minute after you click, a bot plays your move, replies here and closes this issue. "
            f"Then refresh the profile to see the board: https://github.com/{OWNER}")
    return issue_link(title, body)


def move_label(ply, san):
    n = ply // 2 + 1
    return f"{n}. {san}" if ply % 2 == 0 else f"{n}... {san}"


def readme_section(state, board_path):
    board = board_of(state)
    ply = len(state["moves"])
    side = "White" if board.turn == chess.WHITE else "Black"
    out = [START, "", '<p align="center">',
           f'  <img src="./{board_path}" width="460" alt="Community chess board, game #{state["game"]}, {side} to move" />',
           "</p>", "",
           '<p align="center">',
           f"  <b>Game #{state['game']} · {side} to move · move {board.fullmove_number}</b>",
           "</p>", "",
           '<p align="center">',
           '  <img src="./assets/how-to-play.svg" width="100%" alt="How to play: 1. In the table below, click the square you want your piece to move to. '
           '2. On the GitHub page that opens, click the green Create button at the bottom right. 3. Refresh after about a minute: your move and name are on the board." />',
           "</p>", "",
           "> [!TIP]",
           "> **New to GitHub? Here's exactly what to do (about 30 seconds):**",
           ">",
           "> 1. In the table below, find the piece you want to move, then click the square you want it to go to.",
           "> 2. A GitHub page opens with everything already filled in. Don't change anything.",
           "> 3. Click the green **Create** button at the bottom right. On some accounts it says **Submit new issue**.",
           "> 4. Wait about a minute, then refresh this page. Your move is on the board and your name is under **Who played what**.",
           ">",
           "> Not signed in? GitHub asks you to sign in or create a free account first. If you land somewhere else afterwards, just come back and click your move again.",
           "",
           "<details open>", f"<summary><b>👉 Pick {side}'s next move</b></summary>", "<br />", "",
           "| piece | from | play it |", "| :-- | :--: | :-- |"]
    by_from = {}
    for mv in board.legal_moves:
        by_from.setdefault(mv.from_square, []).append(mv)
    order = sorted(by_from, key=lambda sq: (-board.piece_type_at(sq), sq))
    for sq in order:
        pt = board.piece_type_at(sq)
        links = []
        for mv in sorted(by_from[sq], key=lambda m: (m.to_square, m.promotion or 0)):
            label = chess.square_name(mv.to_square)
            if board.is_castling(mv):
                label = "O-O" if chess.square_file(mv.to_square) == 6 else "O-O-O"
            if mv.promotion:
                label += f"={chess.piece_symbol(mv.promotion).upper()}"
            links.append(f"[{label}]({move_issue(board, mv, ply)})")
        out.append(f"| {PIECE_GLYPH[pt]} {PIECE_NAMES[pt]} | **{chess.square_name(sq)}** | {' · '.join(links)} |")
    out += ["", "</details>", "", "<details>", "<summary><b>📜 Who played what</b></summary>", "<br />", ""]
    if state["moves"]:
        out += ["| # | move | player | date |", "| --: | :-- | :-- | :-- |"]
        for m in reversed(state["moves"][-12:]):
            out.append(f"| {m['ply'] + 1} | `{move_label(m['ply'], m['san'])}` | [@{m['user']}](https://github.com/{m['user']}) | {m['date']} |")
    else:
        out.append("No moves yet in this game. Be the first! 🎉")
    out += ["", "</details>", "", "<details>", "<summary><b>🏆 Top players (all games)</b></summary>", "<br />", ""]
    if state["players"]:
        out += ["| moves | player |", "| --: | :-- |"]
        top = sorted(state["players"].items(), key=lambda kv: (-kv[1], kv[0].lower()))[:10]
        for user, n in top:
            out.append(f"| {n} | [@{user}](https://github.com/{user}) |")
    else:
        out.append("The leaderboard is empty. Your name could be first.")
    if state["history"]:
        out += ["", "**Finished games:** " + " · ".join(
            f"[#{h['game']}](chess/games/game-{h['game']}.pgn) {h['result']}" for h in state["history"][-8:])]
    out += ["", "</details>", "", END]
    return "\n".join(out)


def write_readme(state, board_path):
    text = README.read_text()
    if START not in text or END not in text:
        raise SystemExit(f"README is missing the {START} / {END} markers")
    pre, rest = text.split(START, 1)
    _, post = rest.split(END, 1)
    README.write_text(pre + readme_section(state, board_path) + post)


# ---------------------------------------------------------------------------- game end
def archive(state, board):
    game = chess.pgn.Game.from_board(board)
    game.headers["Event"] = f"Community chess on github.com/{OWNER}"
    game.headers["Site"] = f"https://github.com/{OWNER}"
    game.headers["Date"] = dt.date.today().strftime("%Y.%m.%d")
    game.headers["Round"] = str(state["game"])
    game.headers["White"] = "Community"
    game.headers["Black"] = "Community"
    node = game
    for m in state["moves"]:
        node = node.next()
        node.comment = f"@{m['user']}"
    GAMES.mkdir(parents=True, exist_ok=True)
    (GAMES / f"game-{state['game']}.pgn").write_text(str(game) + "\n")


def result_text(outcome):
    if outcome.termination == chess.Termination.CHECKMATE:
        return ("White" if outcome.winner else "Black") + " wins by checkmate"
    return "Draw (" + outcome.termination.name.replace("_", " ").lower() + ")"


# ---------------------------------------------------------------------------- main
def reply(msg):
    path = os.environ.get("REPLY_FILE")
    if path:
        Path(path).write_text(msg + "\n")
    print(msg)


def commit_msg(msg):
    path = os.environ.get("COMMIT_FILE")
    if path:
        Path(path).write_text(msg + "\n")


def play():
    title = os.environ.get("ISSUE_TITLE", "").strip()
    user = os.environ.get("ISSUE_USER", "").strip()
    profile = f"https://github.com/{OWNER}"
    if not USER_RE.match(user):
        return reply("Sorry, I couldn't read your GitHub username, so the move wasn't played.")
    state = load()
    board = board_of(state)

    if re.search(r"(?:^|\s)chess\|new$", title.lower()):
        if user.lower() != OWNER.lower():
            return reply(f"Only @{OWNER} can reset the game. You can still play the next move from the [profile]({profile}). ♟")
        state = new_state(state["game"] + 1, state["history"], state["players"])
        path = render_board(state)
        save(state); write_readme(state, path); commit_msg(f"chess: new game #{state['game']}")
        return reply(f"New game #{state['game']} started. [Make the first move]({profile})!")

    m = MOVE_RE.search(title)
    if not m:
        return reply("I couldn't read that move. Please use one of the links on the "
                     f"[profile]({profile}): they fill everything in for you.")
    uci, ply = m.group(1), int(m.group(2))
    if ply != len(state["moves"]):
        return reply("Someone made a move just before you, so the board has changed. "
                     f"Refresh the [profile]({profile}) and pick again. ♟")
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        return reply(f"`{uci}` isn't a legal move in the current position. "
                     f"Try one from the list on the [profile]({profile}).")

    san = board.san(move)
    board.push(move)
    state["moves"].append({"ply": ply, "uci": uci, "san": san, "user": user,
                           "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")})
    state["players"][user] = state["players"].get(user, 0) + 1
    msg = f"♟ Nice move, @{user}! You played **{move_label(ply, san)}**."

    outcome = board.outcome(claim_draw=True)
    if outcome:
        res = result_text(outcome)
        state["fen"] = board.fen()
        archive(state, board)
        state["history"].append({"game": state["game"], "result": outcome.result(), "how": res,
                                 "moves": len(state["moves"]), "date": state["moves"][-1]["date"]})
        msg += f"\n\n🏁 **Game #{state['game']} is over: {res}.** A fresh game has started, come back and open it!"
        state = new_state(state["game"] + 1, state["history"], state["players"])
    else:
        side = "White" if board.turn == chess.WHITE else "Black"
        state["fen"] = board.fen()
        msg += (f"\n\nThe board on the [profile]({profile}) is updated. Refresh it to see your move "
                f"and your name under **Who played what**. It's {side}'s turn now. Share it with a friend to play next! 🎉")
    path = render_board(state)
    save(state)
    write_readme(state, path)
    commit_msg(f"chess: {move_label(ply, san)} by @{user}")
    reply(msg)


def init():
    state = load()
    state["fen"] = board_of(state).fen()
    path = render_board(state)
    save(state)
    write_readme(state, path)
    print("chess ready:", path)


if __name__ == "__main__":
    init() if "--init" in sys.argv else play()
