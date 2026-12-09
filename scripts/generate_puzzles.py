"""Gera exercícios táticos verificados pelo Stockfish.

O script joga partidas do Stockfish contra ele mesmo em força reduzida (que
cometem erros reais) e procura posições em que o lado a jogar tem uma tática
com lance ÚNICO: mate forçado ou ganho decisivo de material. Cada candidato é
reverificado em profundidade alta; a linha de solução termina quando o lance
seguinte do jogador deixa de ser único.

Uso:
    python scripts/generate_puzzles.py --games 300 --out chesscheck/data/puzzles.json

O resultado é determinístico para uma mesma semente e versão do Stockfish.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import random
import sys
from pathlib import Path

import chess
import chess.engine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chesscheck.classifier import PIECE_VALUES, is_sacrifice, static_exchange  # noqa: E402
from chesscheck.engine import find_stockfish  # noqa: E402
from chesscheck.winprob import MATE_CP, centipawns_to_win_pct, score_to_cp  # noqa: E402

SCAN_DEPTH = 12
VERIFY_DEPTH = 20
REPLY_DEPTH = 18
MIN_GAIN_CP = 250  # o lance do oponente precisa ter criado a chance
MIN_FINAL_CP = 250  # vantagem mínima ao fim da solução (não mate)
UNIQUE_GAP = 0.20  # diferença de Win% entre 1º e 2º lance para ser "único"
MAX_USER_MOVES = 3
MAX_MATE_MOVES = 4


def is_mate_cp(cp: float) -> bool:
    return abs(cp) >= MATE_CP - 1_000


def material(board: chess.Board, color: chess.Color) -> int:
    return sum(
        PIECE_VALUES[p.piece_type] for p in board.piece_map().values() if p.color == color
    )


def top2(engine: chess.engine.SimpleEngine, board: chess.Board, depth: int):
    infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=2)
    pov = board.turn
    out = []
    for info in infos:
        if info.get("pv"):
            out.append((info["pv"][0], score_to_cp(info["score"].pov(pov))))
    return out


def unique(best_cp: float, second_cp: float | None) -> bool:
    if second_cp is None:
        return True
    if is_mate_cp(best_cp) and best_cp > 0:
        # Mate: o 2º lance não pode também levar a mate.
        return not (is_mate_cp(second_cp) and second_cp > 0)
    return centipawns_to_win_pct(best_cp) - centipawns_to_win_pct(second_cp) >= UNIQUE_GAP


def build_solution(engine, start: chess.Board):
    """Retorna (lances UCI, mate_in | None) ou None se não for um bom exercício."""
    board = start.copy()
    user = board.turn
    line: list[str] = []
    mate_in = None
    user_moves = 0
    first_best = None
    while True:
        cands = top2(engine, board, VERIFY_DEPTH)
        if not cands:
            break
        (m1, c1), second = cands[0], (cands[1] if len(cands) > 1 else (None, None))
        if user_moves == 0:
            first_best = c1
            if c1 < MIN_FINAL_CP:
                return None
        board.push(m1)
        delivers_mate = board.is_checkmate()
        board.pop()
        # No lance final de mate qualquer mate é aceito; nos demais exige unicidade.
        if not delivers_mate and not unique(c1, second[1]):
            if user_moves == 0:
                return None
            break
        line.append(m1.uci())
        board.push(m1)
        user_moves += 1
        if board.is_checkmate():
            mate_in = user_moves
            break
        limit = MAX_MATE_MOVES if is_mate_cp(first_best) else MAX_USER_MOVES
        if user_moves >= limit:
            if is_mate_cp(first_best):
                return None  # mate longo demais
            break
        reply = engine.play(board, chess.engine.Limit(depth=REPLY_DEPTH)).move
        if reply is None:
            break
        line.append(reply.uci())
        board.push(reply)

    if line and len(line) % 2 == 0:
        line.pop()  # a solução termina com lance do jogador
    if not line:
        return None
    if mate_in is None:
        if is_mate_cp(first_best):
            return None  # mate não concluído dentro do limite
        # Exige ganho real de material ao fim da linha.
        end = start.copy()
        for u in line:
            end.push(chess.Move.from_uci(u))
        gain = (material(end, user) - material(end, not user)) - (
            material(start, user) - material(start, not user)
        )
        # Considera também a peça que o oponente perderá no próximo lance.
        threat = max(
            (static_exchange(end, sq) for sq, p in end.piece_map().items() if p.color == user),
            default=0,
        )
        if gain - threat < 2 and not any(len(u) == 5 for u in line[::2]):
            return None
    return line, mate_in


def detect_themes(start: chess.Board, line: list[str], mate_in: int | None) -> list[str]:
    themes: list[str] = []
    board = start.copy()
    first = chess.Move.from_uci(line[0])
    user = board.turn
    if mate_in:
        themes.append(f"Mate em {mate_in}")
        final = start.copy()
        for u in line:
            final.push(chess.Move.from_uci(u))
        king = final.king(not user)
        last = chess.Move.from_uci(line[-1])
        piece = final.piece_at(last.to_square)
        back_rank = chess.square_rank(king) in (0, 7)
        if back_rank and piece and piece.piece_type in (chess.ROOK, chess.QUEEN):
            themes.append("Mate no corredor")
        if piece and piece.piece_type == chess.KNIGHT and all(
            (q := final.piece_at(sq)) is not None and q.color != user
            for sq in chess.SquareSet(chess.BB_KING_ATTACKS[king])
        ):
            themes.append("Mate sufocado")
    if is_sacrifice(board, first):
        themes.append("Sacrifício")
    if any(len(u) == 5 for u in line[::2]):
        themes.append("Promoção")

    if board.is_capture(first) and len(line) == 1 and not mate_in:
        themes.append("Peça pendurada")
    board.push(first)
    attacked = [
        sq
        for sq in board.attacks(first.to_square)
        if (p := board.piece_at(sq)) is not None
        and p.color != user
        and (p.piece_type == chess.KING or PIECE_VALUES[p.piece_type] >= 3)
    ]
    if len(attacked) >= 2 and not mate_in:
        themes.append("Garfo (duplo ataque)")
    if board.is_check() and not (
        board.attacks(first.to_square) & board.pieces(chess.KING, not user)
    ):
        themes.append("Xeque descoberto")
    if not themes or themes == ["Sacrifício"]:
        themes.append("Combinação")
    return themes


def difficulty_track(start: chess.Board, line: list[str], mate_in: int | None, themes) -> int:
    board = start.copy()
    first = chess.Move.from_uci(line[0])
    quiet = not board.is_capture(first) and not board.gives_check(first)
    user_moves = (len(line) + 1) // 2
    if mate_in:
        track = {1: 1, 2: 2, 3: 3}.get(mate_in, 5)
    elif "Peça pendurada" in themes:
        track = 1
    else:
        track = user_moves + 1
    if "Sacrifício" in themes:
        track += 1
    if quiet and not (mate_in == 1):
        track += 1
    return max(1, min(6, track))


def difficulty_score(p: dict) -> float:
    """Pontuação de dificuldade usada para distribuir os puzzles nas trilhas."""
    board = chess.Board(p["fen"])
    first = chess.Move.from_uci(p["solution"][0])
    user_moves = (len(p["solution"]) + 1) // 2
    score = user_moves * 1.0
    if p.get("mate_in"):
        score += 0.5 * p["mate_in"]
    if "Sacrifício" in p["themes"]:
        score += 1.5
    if not board.is_capture(first) and not board.gives_check(first):
        score += 1.0  # lance inicial silencioso é mais difícil de ver
    if "Xeque descoberto" in p["themes"]:
        score += 0.5
    score += len(list(board.legal_moves)) / 100  # desempate: mais opções
    return score


def select_by_track(puzzles: list[dict], per_track: int, seed: int) -> list[dict]:
    """Trilha 1: mate em 1 e peça pendurada; trilhas 2–6: quantis de dificuldade."""
    for p in puzzles:  # recalcula os temas com a versão atual do detector
        p["themes"] = detect_themes(chess.Board(p["fen"]), p["solution"], p.get("mate_in"))
    easy = [p for p in puzzles if p.get("mate_in") == 1 or "Peça pendurada" in p["themes"]]
    rest = [p for p in puzzles if p not in easy]
    rng = random.Random(seed)
    rng.shuffle(easy)
    for p in easy:
        p["track"] = 1
    selected = easy[:per_track]
    rest.sort(key=difficulty_score)
    n = len(rest)
    for i, p in enumerate(rest):
        p["track"] = 2 + min(4, i * 5 // max(1, n))
    for track in range(2, 7):
        group = [p for p in rest if p["track"] == track]
        rng.shuffle(group)
        selected.extend(group[:per_track])
    for p in selected:
        p.pop("source_game", None)
    selected.sort(key=lambda p: (p["track"], difficulty_score(p), p["fen"]))
    for i, p in enumerate(selected, 1):
        p["id"] = f"P{i:03d}"
    return selected


def alternatives(engine, board: chess.Board, depth: int = 10, n: int = 4):
    """2º a n-ésimo melhores lances (erros plausíveis) com suas avaliações."""
    infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=n)
    pov = board.turn
    return [
        (info["pv"][0], score_to_cp(info["score"].pov(pov)))
        for info in infos[1:]
        if info.get("pv")
    ]


def play_and_scan(args) -> list[dict]:
    game_idx, seed = args
    rng = random.Random(seed)
    path = find_stockfish()
    found: list[dict] = []
    with chess.engine.SimpleEngine.popen_uci(path) as player, chess.engine.SimpleEngine.popen_uci(
        path
    ) as analyst:
        skill = rng.randint(0, 8)
        blunder_rate = rng.choice([0.0, 0.03, 0.06])
        player.configure({"Skill Level": skill})
        board = chess.Board()
        for _ in range(rng.randint(2, 6)):  # aberturas variadas
            board.push(rng.choice(list(board.legal_moves)))
            if board.is_game_over():
                return found
        prev_eval_opp = None  # avaliação da posição anterior, POV de quem jogou

        def record(position: chess.Board, built) -> None:
            line, mate_in = built
            themes = detect_themes(position, line, mate_in)
            found.append(
                {
                    "fen": position.fen(),
                    "last_move": position.peek().uci(),
                    "solution": line,
                    "mate_in": mate_in,
                    "themes": themes,
                    "track": difficulty_track(position, line, mate_in, themes),
                    "source_game": game_idx,
                }
            )

        while not board.is_game_over() and board.ply() < 160:
            infos = top2(analyst, board, SCAN_DEPTH)
            if not infos:
                break
            best_cp = infos[0][1]
            if (
                prev_eval_opp is not None
                and board.ply() >= 8
                and best_cp - (-prev_eval_opp) >= MIN_GAIN_CP
                and best_cp >= MIN_FINAL_CP
                and unique(best_cp, infos[1][1] if len(infos) > 1 else None)
            ):
                built = build_solution(analyst, board)
                if built:
                    record(board, built)
            # Ramificações: erros plausíveis do lado a jogar (2º a 4º lances
            # da engine) costumam criar táticas mais sutis que os lances ao acaso.
            for alt, alt_cp in alternatives(analyst, board):
                if best_cp - alt_cp < MIN_GAIN_CP // 2:
                    continue
                board.push(alt)
                cands = top2(analyst, board, SCAN_DEPTH)
                if (
                    cands
                    and cands[0][1] - (-best_cp) >= MIN_GAIN_CP
                    and cands[0][1] >= MIN_FINAL_CP
                    and unique(cands[0][1], cands[1][1] if len(cands) > 1 else None)
                ):
                    built = build_solution(analyst, board)
                    if built:
                        record(board, built)
                board.pop()
            # Na próxima iteração, -prev_eval_opp é a avaliação antes do lance
            # do oponente, do POV de quem vai jogar.
            prev_eval_opp = best_cp
            # O lado a jogar usa a força reduzida; isso gera os erros.
            if rng.random() < blunder_rate:
                mv = rng.choice(list(board.legal_moves))  # erro "humano" grosseiro
            else:
                mv = player.play(board, chess.engine.Limit(time=0.02)).move
            if mv is None:
                break
            board.push(mv)
    return found


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 1))
    ap.add_argument("--seed", type=int, default=2000)
    ap.add_argument("--per-track", type=int, default=30)
    ap.add_argument("--out", default="chesscheck/data/puzzles.json")
    ap.add_argument("--from-raw", help="só refaz a seleção a partir de um .raw.json")
    args = ap.parse_args()

    if args.from_raw:
        puzzles = json.loads(Path(args.from_raw).read_text(encoding="utf-8"))
        selected = select_by_track(puzzles, args.per_track, args.seed)
        Path(args.out).write_text(json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8")
        counts = [sum(1 for p in selected if p["track"] == t) for t in range(1, 7)]
        print(f"{len(selected)} exercícios salvos em {args.out}; por trilha: {counts}")
        return

    raw = Path(args.out).with_suffix(".raw.json")
    raw.parent.mkdir(parents=True, exist_ok=True)
    jobs = [(i, args.seed * 100_003 + i) for i in range(args.games)]
    puzzles: list[dict] = []
    seen: set[str] = set()
    with mp.Pool(args.workers) as pool:
        for n, found in enumerate(pool.imap_unordered(play_and_scan, jobs), 1):
            for p in found:
                key = p["fen"].rsplit(" ", 2)[0]
                if key not in seen:
                    seen.add(key)
                    puzzles.append(p)
            counts = [sum(1 for p in puzzles if p["track"] == t) for t in range(1, 7)]
            print(f"[{n}/{args.games}] puzzles por trilha: {counts}", flush=True)
            if n % 20 == 0:  # salva o progresso parcial
                raw.write_text(json.dumps(puzzles, ensure_ascii=False), encoding="utf-8")

    raw.write_text(json.dumps(puzzles, ensure_ascii=False), encoding="utf-8")
    selected = select_by_track(puzzles, args.per_track, args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    selected.sort(key=lambda p: p["id"])
    out.write_text(json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(selected)} exercícios salvos em {out}")


if __name__ == "__main__":
    main()
