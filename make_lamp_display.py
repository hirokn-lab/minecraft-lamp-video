#!/usr/bin/env python3
"""
動画 → Minecraft（Java版）レッドストーンランプ・ディスプレイ用データパック変換ツール

使い方の例:
  python3 make_lamp_display.py 入力.mp4 --width 128 --fps 10 --origin 0 -60 0

生成されるもの:
  <out>/<namespace>/          … データパック本体（ワールドの datapacks フォルダへコピー）
  <out>/preview.mp4           … 白黒化したプレビュー（マイクラに入れる前に確認用）

ゲーム内コマンド:
  /reload
  /function <namespace>:start       … 夜にして真上から見る位置へ移動し、再生
  /function <namespace>:start_low   … 地面すれすれの視点で再生（床置きのみ）
  /function <namespace>:start_rise  … 真上の近くから上昇しながら再生（床置きのみ）
  /function <namespace>:play        … その場で再生
  /function <namespace>:stop        … 停止
"""

import argparse
import json
import os
import shutil
import sys

import cv2
import numpy as np


# ---------------------------------------------------------------- 引数
def parse_args():
    p = argparse.ArgumentParser(description="動画をレッドストーンランプ表示用データパックに変換")
    p.add_argument("video", help="入力動画ファイル、または連番画像の入ったフォルダ")
    p.add_argument("--src-fps", type=float, default=30.0,
                   help="連番画像フォルダを使う時の元のfps (default: 30)")
    p.add_argument("--out", default="out", help="出力フォルダ (default: out)")
    p.add_argument("--namespace", default="lampvideo", help="データパック名・名前空間 (英小文字と_のみ)")
    p.add_argument("--width", type=int, default=96, help="横のマス数 (default: 96)")
    p.add_argument("--height", type=int, default=None, help="縦のマス数 (省略時は動画の縦横比から自動)")
    p.add_argument("--fps", type=int, default=10, choices=[1, 2, 4, 5, 10, 20],
                   help="再生fps。マイクラは1秒20tickなので20の約数のみ (default: 10)")
    p.add_argument("--threshold", type=int, default=-1,
                   help="白黒の境目 0-255。-1で動画全体から自動決定 (default: -1)")
    p.add_argument("--invert", action="store_true", help="白黒を反転（暗い所を点灯させる）")
    p.add_argument("--origin", type=int, nargs=3, default=[0, -60, 0], metavar=("X", "Y", "Z"),
                   help="画面の左上（床置きなら北西角）の座標 (default: 0 -60 0)")
    p.add_argument("--plane", choices=["floor", "wall"], default="floor",
                   help="floor=床に寝かせる（上から見る） / wall=壁に立てる（南向き） (default: floor)")
    p.add_argument("--on-block", default="minecraft:redstone_lamp[lit=true]", help="点灯マスのブロック")
    p.add_argument("--off-block", default="minecraft:redstone_lamp[lit=false]", help="消灯マスのブロック")
    p.add_argument("--no-strict", action="store_true",
                   help="fillのstrictモードを使わない（古い版用。ランプ以外のブロックと組み合わせる）")
    p.add_argument("--pack-version", default="121.0",
                   help="データパック形式番号 (Java 26.3 = 121.0)。他バージョンで遊ぶ時だけ変更")
    p.add_argument("--audio", default=None,
                   help="一緒に流す音声ファイル(mp3など)。リソースパックを作り、再生開始と同時に鳴らす（ffmpegが必要）")
    p.add_argument("--resource-version", default="97.1",
                   help="リソースパック形式番号 (Java 26.3 = 97.1)")
    p.add_argument("--start", type=float, default=0.0, help="開始秒")
    p.add_argument("--no-denoise", action="store_true", help="1マスだけの点（ノイズ）を消す処理をしない")
    p.add_argument("--duration", type=float, default=None, help="変換する長さ（秒）。省略で最後まで")
    p.add_argument("--record", type=int, default=0, metavar="N",
                   help="録画用スロー再生。N倍ゆっくり再生する（音はゲーム内で鳴らさず、編集でN倍速にして付ける）")
    p.add_argument("--rise", type=float, default=4.0,
                   help="start_rise でカメラが上昇する秒数（完成動画での秒数。default: 4）")
    p.add_argument("--rise-hold", type=float, default=1.0,
                   help="start_rise で上昇を始めるまで近くで見せる秒数（default: 1）")
    return p.parse_args()


# ---------------------------------------------------------------- 動画読み込み
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


def iter_frames(a):
    """縮小済みのグレースケール画像を1枚ずつ返す（全部をメモリに載せない）"""
    path, fps, start, duration = a.video, a.fps, a.start, a.duration

    def small(gray):
        if a.height is None:
            a.height = max(1, round(a.width * gray.shape[0] / gray.shape[1]))
        return cv2.resize(gray, (a.width, a.height), interpolation=cv2.INTER_AREA)

    next_t = start
    if os.path.isdir(path):
        files = sorted(f for f in os.listdir(path) if f.lower().endswith(IMAGE_EXTS))
        if not files:
            sys.exit(f"フォルダに画像がありません: {path}")
        for i, name in enumerate(files):
            t = i / a.src_fps
            if t + 1e-9 < start:
                continue
            if duration is not None and t > start + duration:
                break
            if t + 1e-9 < next_t:
                continue
            next_t += 1.0 / fps
            gray = cv2.imdecode(np.fromfile(os.path.join(path, name), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if gray is not None:
                yield small(gray)
        return
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        sys.exit(f"動画を開けませんでした: {path}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    idx = int(round(start * src_fps))
    while True:
        ok, img = cap.read()
        if not ok:
            break
        t = idx / src_fps
        idx += 1
        if duration is not None and t > start + duration:
            break
        if t + 1e-9 < next_t:
            continue
        next_t += 1.0 / fps
        yield small(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    cap.release()


def otsu_threshold(a):
    # 動画全体から間引いて集めた画素で、大津の方法により閾値を決める
    samples = []
    for i, g in enumerate(iter_frames(a)):
        if i % 10 == 0:
            samples.append(g[::4, ::4].reshape(-1))
    if not samples:
        sys.exit("フレームを1枚も読み込めませんでした（開始秒や動画形式を確認してください）")
    t, _ = cv2.threshold(np.concatenate(samples).reshape(-1, 1), 0, 255,
                         cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return int(t)


# ---------------------------------------------------------------- 座標変換
def cell_pos(origin, plane, row, col, height):
    ox, oy, oz = origin
    if plane == "floor":
        return ox + col, oy, oz + row
    # wall: 南向きの壁。上の行ほど高い
    return ox + col, oy + (height - 1 - row), oz


def run_commands(prev, cur, origin, plane, height, on_block, off_block, mode_suffix):
    """前フレームから変わったマスだけを、横に連続する同じ値の区間ごとに fill でまとめる（numpyで高速化）"""
    key = np.where(prev != cur, cur.astype(np.int8) + 1, 0)       # 0=変化なし 1=消灯 2=点灯
    rows = key.shape[0]
    pad = np.zeros((rows, 1), np.int8)
    k = np.hstack([pad, key, pad])
    mid = k[:, 1:-1]
    sr, sc = np.nonzero((mid != 0) & (mid != k[:, :-2]))
    er, ec = np.nonzero((mid != 0) & (mid != k[:, 2:]))
    ox, oy, oz = origin
    cmds = []
    for r, c1, c2 in zip(sr.tolist(), sc.tolist(), ec.tolist()):
        block = on_block if key[r, c1] == 2 else off_block
        if plane == "floor":
            cmds.append(f"fill {ox+c1} {oy} {oz+r} {ox+c2} {oy} {oz+r} {block}{mode_suffix}")
        else:
            y = oy + (height - 1 - r)
            cmds.append(f"fill {ox+c1} {y} {oz} {ox+c2} {y} {oz} {block}{mode_suffix}")
    return cmds


# ---------------------------------------------------------------- 出力
def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def make_sound_pack(a, out, ns):
    """音声を .ogg に変換してリソースパックを作る"""
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("音声の変換に ffmpeg が必要です。PowerShellで次を実行してから、"
                 "PowerShellを開き直してください:\n  winget install --id Gyan.FFmpeg")
    rp = os.path.join(out, f"{ns}_sound")
    if os.path.exists(rp):
        shutil.rmtree(rp)
    sdir = os.path.join(rp, "assets", ns, "sounds")
    os.makedirs(sdir, exist_ok=True)
    cmd = [ffmpeg, "-loglevel", "error", "-y", "-ss", str(a.start), "-i", a.audio]
    if a.duration is not None:
        cmd += ["-t", str(a.duration)]
    cmd += ["-vn", "-ac", "2", "-ar", "44100", "-c:a", "libvorbis", "-q:a", "5",
            os.path.join(sdir, "music.ogg")]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        sys.exit("音声の変換に失敗しました（ファイル名や形式を確認してください）")
    major, _, minor = a.resource_version.partition(".")
    fmt = [int(major), int(minor or 0)]
    write(os.path.join(rp, "pack.mcmeta"), json.dumps({
        "pack": {"description": f"Lamp video sound ({ns})", "min_format": fmt, "max_format": fmt}
    }, indent=2) + "\n")
    write(os.path.join(rp, "assets", ns, "sounds.json"), json.dumps({
        "music": {"sounds": [{"name": f"{ns}:music", "stream": True}]}
    }, indent=2) + "\n")
    print(f"  音声リソースパック: {rp}")


def main():
    a = parse_args()
    ns = a.namespace
    if not ns.replace("_", "").isalnum() or ns.lower() != ns:
        sys.exit("--namespace は英小文字・数字・_ のみにしてください")

    print("動画を確認中…")
    first = next(iter_frames(a), None)
    if first is None:
        sys.exit("フレームを1枚も読み込めませんでした（開始秒や動画形式を確認してください）")
    W, H = a.width, a.height
    if a.threshold >= 0:
        thr = a.threshold
    else:
        print("  明るさの閾値を計算中…")
        thr = otsu_threshold(a)
    print(f"  {W}x{H} = {W*H:,}マス / {a.fps}fps / 閾値 {thr}")

    def to_bits(g):
        b = g > thr
        if a.invert:
            b = ~b
        if not a.no_denoise:
            # 周りと違う1マスだけの点（JPEGノイズや中間の灰色が原因）を消す
            b = cv2.medianBlur(b.astype(np.uint8) * 255, 3) > 127
        return b

    out = a.out
    os.makedirs(out, exist_ok=True)
    pack = os.path.join(out, ns)
    if os.path.exists(pack):
        shutil.rmtree(pack)
    fdir = os.path.join(pack, "data", ns, "function")
    suffix = "" if a.no_strict else " strict"
    ticks = (20 // a.fps) * max(1, a.record)
    if a.record and a.audio:
        print("※ --record では音はゲーム内で鳴らしません（編集で付けます）。--audio は無視します")
        a.audio = None

    # pack.mcmeta
    # 26.x 以降は min_format / max_format（[メジャー, マイナー]）で指定する
    major, _, minor = a.pack_version.partition(".")
    fmt = [int(major), int(minor or 0)]
    write(os.path.join(pack, "pack.mcmeta"), json.dumps({
        "pack": {
            "description": f"Lamp video: {os.path.basename(os.path.normpath(a.video))} ({W}x{H}, {a.fps}fps)",
            "min_format": fmt,
            "max_format": fmt,
        }
    }, ensure_ascii=False, indent=2) + "\n")

    # 範囲
    corners = [cell_pos(a.origin, a.plane, r, c, H) for r in (0, H - 1) for c in (0, W - 1)]
    xs = [p[0] for p in corners]; ys = [p[1] for p in corners]; zs = [p[2] for p in corners]
    x1, x2, y1, y2, z1, z2 = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)

    # load: 状態用スコアボード
    write(os.path.join(fdir, "load.mcfunction"),
          f"scoreboard objectives add {ns}.state dummy\n")
    write(os.path.join(pack, "data", "minecraft", "tags", "function", "load.json"),
          json.dumps({"values": [f"{ns}:load"]}) + "\n")

    # setup: チャンク常時読み込み＋画面を消灯で敷く（行ごとに分けて fill 上限を回避）
    # forceload は1回256チャンクまでなので、16x16チャンクずつに分ける
    setup = []
    cx1, cx2, cz1, cz2 = x1 >> 4, x2 >> 4, z1 >> 4, z2 >> 4
    for bx in range(cx1, cx2 + 1, 16):
        for bz in range(cz1, cz2 + 1, 16):
            ex, ez = min(bx + 15, cx2), min(bz + 15, cz2)
            setup.append(f"forceload add {bx*16} {bz*16} {ex*16+15} {ez*16+15}")
    if a.plane == "floor":
        for z in range(z1, z2 + 1):
            setup.append(f"fill {x1} {y1} {z} {x2} {y1} {z} {a.off_block}{suffix}")
    else:
        for y in range(y1, y2 + 1):
            setup.append(f"fill {x1} {y} {z1} {x2} {y} {z1} {a.off_block}{suffix}")
    setup.append(f'tellraw @a {{"text":"[{ns}] 画面を設置しました ({W}x{H})","color":"green"}}')
    write(os.path.join(fdir, "setup.mcfunction"), "\n".join(setup) + "\n")

    # 音声（リソースパック）
    sound_cmd = ""
    stop_sound = ""
    if a.audio:
        make_sound_pack(a, out, ns)
        # ステレオ音源はMinecraftでは位置に関係なく鳴る
        sound_cmd = f"execute as @a at @s run playsound {ns}:music master @s ~ ~ ~ 1 1 1\n"
        stop_sound = f"stopsound @a master {ns}:music\n"

    # play / stop
    write(os.path.join(fdir, "play.mcfunction"),
          f"function {ns}:setup\n"
          f"{stop_sound}"
          f"scoreboard players set #frame {ns}.state 0\n"
          f"{sound_cmd}"
          # ReplayMod の記録から再生開始の瞬間を見つけるための目印（画面下に一瞬出るだけ）
          f'title @a actionbar {{"text":"LAMPSYNC_START","color":"dark_gray"}}\n'
          f"function {ns}:f/0\n")
    write(os.path.join(fdir, "stop.mcfunction"),
          f"scoreboard players set #frame {ns}.state -1\n"
          f"{stop_sound}"
          f'tellraw @a {{"text":"[{ns}] 停止しました（/gamemode creative で元に戻せます）","color":"yellow"}}\n')

    # start: 夜にする→見る位置に足場を置いて移動→再生 を1コマンドで
    #   画角(縦70°/横約100°)に画面全体が収まる距離を計算
    dist = int(np.ceil(max(0.42 * W, 0.71 * H))) + 3
    cx = (x1 + x2) // 2
    if a.plane == "floor":
        cz = (z1 + z2) // 2
        vy = y1 + dist
        # スペクテイターモードで浮かぶ（足場のガラスが映らず、手も映らない）
        view = ["gamemode spectator @s", f"tp @s {cx}.5 {vy} {cz}.5 180 90"]
    else:
        cy = (y1 + y2) // 2
        vz = z1 + dist
        view = ["gamemode spectator @s", f"tp @s {cx}.5 {cy}.5 {vz}.5 180 0"]
    # 画面のチャンクが全部読み込まれるまで再生しない（未読み込みの場所には fill できないため）
    loaded_checks = []
    for bx in range(cx1, cx2 + 1):
        for bz in range(cz1, cz2 + 1):
            px = min(max(bx * 16, x1), x2)
            pz = min(max(bz * 16, z1), z2)
            loaded_checks.append(
                f"execute unless loaded {px} {y1} {pz} run return run tellraw @s "
                f'{{"text":"[{ns}] 画面のチャンクを読み込み中です。10秒ほど待ってから、もう一度 start を実行してください","color":"gold"}}')
    forceloads = [l for l in setup if l.startswith("forceload")]
    if a.plane == "floor":
        # 地面すれすれから画面を見渡す視点（ランプのブロックだとわかる映像用）
        lz = z2 - max(12, H // 10)
        write(os.path.join(fdir, "start_low.mcfunction"),
              "\n".join(forceloads + loaded_checks) + "\n"
              "time set midnight\n"
              "gamemode spectator @s\n"
              f"tp @s {cx}.5 {y1 + 5} {lz}.5 180 25\n"
              f"function {ns}:play\n")
    if a.plane == "floor":
        # ランプの真上すれすれから、全体が見える高さまで上昇しながら再生する視点
        #   上昇は「最初速く、だんだんゆっくり」(ease-out)。残り距離を毎tick一定割合ずつ縮める
        slow = max(1, a.record)
        steps = max(1, round(a.rise * 20 * slow))
        hold = max(1, round(a.rise_hold * 20 * slow))
        y0 = y1 + 3
        S = 10000
        k = max(1, round((1 - 0.004 ** (1 / steps)) * S))   # 最後に残り0.4%になる減り方
        st = f"{ns}.state"
        write(os.path.join(fdir, "start_rise.mcfunction"),
              "\n".join(forceloads + loaded_checks) + "\n"
              "time set midnight\n"
              "gamemode spectator @s\n"
              f"tag @a remove {ns}.cam\n"
              f"tag @s add {ns}.cam\n"
              f"tp @s {cx}.5 {y0} {cz}.5 180 90\n"
              f"scoreboard players set #rise {st} {steps}\n"
              f"scoreboard players set #rem {st} {(vy - y0) * 1000}\n"
              f"scoreboard players set #k {st} {k}\n"
              f"scoreboard players set #S {st} {S}\n"
              f"function {ns}:play\n"
              f"schedule function {ns}:rise/step {hold}t\n")
        write(os.path.join(fdir, "rise", "step.mcfunction"),
              f"execute unless score #rise {st} matches 1.. run return run function {ns}:rise/end\n"
              f"scoreboard players operation #dec {st} = #rem {st}\n"
              f"scoreboard players operation #dec {st} *= #k {st}\n"
              f"scoreboard players operation #dec {st} /= #S {st}\n"
              f"execute if score #dec {st} matches ..0 run scoreboard players set #dec {st} 1\n"
              f"scoreboard players operation #rem {st} -= #dec {st}\n"
              f"execute if score #rem {st} matches ..-1 run scoreboard players set #rem {st} 0\n"
              f"scoreboard players set #y {st} {vy * 1000}\n"
              f"scoreboard players operation #y {st} -= #rem {st}\n"
              f"execute store result storage {ns}:cam y double 0.001 run scoreboard players get #y {st}\n"
              f"function {ns}:rise/tp with storage {ns}:cam\n"
              f"scoreboard players remove #rise {st} 1\n"
              f"schedule function {ns}:rise/step 1t\n")
        write(os.path.join(fdir, "rise", "tp.mcfunction"),
              f"$execute as @a[tag={ns}.cam] run tp @s {cx}.5 $(y) {cz}.5 180 90\n")
        write(os.path.join(fdir, "rise", "end.mcfunction"),
              f"execute as @a[tag={ns}.cam] run tp @s {cx}.5 {vy} {cz}.5 180 90\n"
              f"tag @a remove {ns}.cam\n")
    write(os.path.join(fdir, "start.mcfunction"),
          "\n".join(forceloads + loaded_checks) + "\n"
          "time set midnight\n" + "\n".join(view) + "\n" + f"function {ns}:play\n")

    # フレーム（1枚ずつ処理して、次のフレームが来たら前のフレームのファイルを書き出す）
    scale = max(1, 480 // max(W, H))
    pw, ph = W * scale, H * scale
    if pw > 1280:                      # 大きい画面のプレビューは縮小
        pw, ph = 1280, max(1, round(1280 * H / W))
    vw = cv2.VideoWriter(os.path.join(out, "preview.mp4"),
                         cv2.VideoWriter_fourcc(*"mp4v"), a.fps, (pw, ph))
    on_col = np.array([60, 190, 255], np.uint8)   # BGR: ランプっぽいオレンジ
    off_col = np.array([20, 40, 70], np.uint8)

    prev = np.zeros((H, W), dtype=bool)
    total_cmds = 0
    max_cmds = 0
    pending = None          # (番号, 本文) 次のフレームが来るまで保留
    n = 0
    for i, g in enumerate(iter_frames(a)):
        cur = to_bits(g)
        if pending is not None:
            j, body = pending
            body.append(f"scoreboard players set #frame {ns}.state {i}")
            body.append(f"schedule function {ns}:f/{i} {ticks}t")
            write(os.path.join(fdir, "f", f"{j}.mcfunction"), "\n".join(body) + "\n")
        # 今の再生位置と一致しないチェーン（二重再生・古い再生の残り）はここで止まる
        body = [f"execute unless score #frame {ns}.state matches {i} run return 0"]
        # 数秒ごとに画面全体を書き直して、ずれた点を自動修正する
        #   （勝手に消えるのはレッドストーンランプだけなので、それ以外のブロックでは行わない＝軽くなる）
        refresh = "redstone_lamp" in a.on_block and i > 0 and i % (a.fps * 3) == 0
        base = ~cur if refresh else prev
        cmds = run_commands(base, cur, a.origin, a.plane, H, a.on_block, a.off_block, suffix)
        body += cmds
        total_cmds += len(cmds)
        max_cmds = max(max_cmds, len(cmds))
        pending = (i, body)
        prev = cur
        n = i + 1

        img = np.where(cur[..., None], on_col, off_col).astype(np.uint8)
        interp = cv2.INTER_NEAREST if (pw, ph) == (W * scale, H * scale) else cv2.INTER_AREA
        vw.write(cv2.resize(img, (pw, ph), interpolation=interp))
        if n % 100 == 0:
            print(f"  {n}フレーム処理済み…", flush=True)
    j, body = pending
    body.append(f"scoreboard players set #frame {ns}.state -1")
    body.append(f'tellraw @a {{"text":"[{ns}] 再生終了","color":"aqua"}}')
    body.append(f'title @a actionbar {{"text":"LAMPSYNC_END","color":"dark_gray"}}')
    write(os.path.join(fdir, "f", f"{j}.mcfunction"), "\n".join(body) + "\n")
    vw.release()

    # ReplayMod 用カメラパス作成ツール（make_replay_paths.py）が読む情報
    info = {"namespace": ns, "plane": a.plane, "x1": x1, "x2": x2, "y1": y1, "z1": z1, "z2": z2,
            "cx": cx, "frames": n, "ticks_per_frame": ticks, "record": max(1, a.record),
            "start": a.start, "rise": a.rise, "rise_hold": a.rise_hold}
    if a.plane == "floor":
        info.update({"cz": cz, "top_y": vy, "low_y": y1 + 5, "low_z": lz})
    write(os.path.join(out, "replay_info.json"), json.dumps(info, ensure_ascii=False, indent=1))

    print(f"完了: {pack}（{n}フレーム）")
    print(f"  コマンド総数 {total_cmds:,} / 1フレーム最大 {max_cmds:,}")
    print(f"  画面の範囲: ({x1},{y1},{z1}) 〜 ({x2},{y2},{z2})")
    print(f"  プレビュー: {os.path.join(out, 'preview.mp4')}")
    print(f"  ゲーム内で /reload のあと /function {ns}:start で見る位置に移動して再生")
    if a.plane == "floor":
        print(f"  地面すれすれの視点で撮るときは /function {ns}:start_low")
        print(f"  真上の近くから上昇していく視点で撮るときは /function {ns}:start_rise")
    if a.record:
        secs = n * ticks / 20
        print(f"  録画モード: 1コマ {ticks}tick、録画時間 約{secs/60:.0f}分。編集で {a.record}倍速にしてください")


if __name__ == "__main__":
    main()
