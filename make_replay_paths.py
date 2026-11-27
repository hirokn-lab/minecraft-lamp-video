"""
ReplayMod の記録（.mcpr）に、ランプ画面用のカメラパスを自動で書き込むツール。

  1) paths : 記録の中から再生開始の目印（LAMPSYNC_START）を探して、
             「top（真上）」「low（地面）」「rise（上昇）」のカメラパスを書き込む
  2) short : ReplayMod で書き出した2本の動画と音声を、縦長ショートに合成する

使い方（PowerShell で lamp フォルダから）
  python make_replay_paths.py paths
  python make_replay_paths.py short top.mp4 low.mp4 --audio bad.mp3

※ paths は Minecraft で記録を開いていない状態で実行してください。
"""
import argparse
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile

MARK_START = b"LAMPSYNC_START"
MARK_END = b"LAMPSYNC_END"


def default_mcpr():
    d = os.path.join(os.environ.get("APPDATA", ""), ".minecraft", "replay_recordings")
    files = [f for f in glob.glob(os.path.join(d, "*.mcpr"))]
    if not files:
        sys.exit(f"記録ファイルが見つかりません: {d}\n  ファイルを直接指定してください")
    return max(files, key=os.path.getmtime)


def find_markers(mcpr):
    """recording.tmcpr の中から目印の時刻(ms)を探す。形式: [時刻 int32][長さ int32][パケット]"""
    starts, ends = [], []
    with zipfile.ZipFile(mcpr) as z, z.open("recording.tmcpr") as f:
        n = 0
        while True:
            head = f.read(8)
            if len(head) < 8:
                break
            t, length = struct.unpack(">ii", head)
            data = f.read(length)
            if length < 400:
                if MARK_START in data:
                    starts.append(t)
                elif MARK_END in data:
                    ends.append(t)
            n += 1
            if n % 2_000_000 == 0:
                print(f"  {n:,}パケット読み込み済み…", flush=True)
    return starts, ends


def time_path(points):
    """points: [(動画の時刻ms, 記録の時刻ms), ...]"""
    return {
        "keyframes": [{"time": int(v), "properties": {"timestamp": int(r)}} for v, r in points],
        "segments": [0] * (len(points) - 1),
        "interpolators": [{"type": "linear", "properties": ["timestamp"]}],
    }


def pos_path(points):
    """points: [(動画の時刻ms, (x,y,z), (yaw,pitch,roll)), ...]  直線補間で固定"""
    kfs = []
    for i, (v, pos, rot) in enumerate(points):
        props = {"camera:position": [float(c) for c in pos],
                 "camera:rotation": [float(c) for c in rot]}
        if i < len(points) - 1:
            props["interpolationFixed"] = None     # 「直線補間」を固定する印
        kfs.append({"time": int(v), "properties": props})
    return {
        "keyframes": kfs,
        "segments": [0] * (len(points) - 1),
        "interpolators": [{"type": "linear", "properties": ["camera:position", "camera:rotation"]}],
    }


def cmd_paths(a):
    info_path = a.info
    if not os.path.exists(info_path):
        sys.exit(f"{info_path} がありません。新しい make_lamp_display.py で変換し直してください")
    info = json.load(open(info_path, encoding="utf-8"))
    if info.get("plane") != "floor":
        sys.exit("今は床（--plane floor）の画面だけに対応しています")
    mcpr = a.mcpr or default_mcpr()
    print(f"記録ファイル: {mcpr}")

    rec = info["record"]
    frame_ms = info["ticks_per_frame"] * 50          # ゲーム内の1コマの長さ
    n = info["frames"]
    video_frame = frame_ms / rec                     # 完成動画での1コマの長さ
    video_len = n * video_frame

    if a.t0 is not None:
        t0 = int(a.t0 * 1000)
        t_end = t0 + (n - 1) * frame_ms
        print(f"開始時刻（手入力）: {a.t0:.2f}秒")
    else:
        print("再生開始の目印を探しています…（大きい記録だと数分かかります）")
        starts, ends = find_markers(mcpr)
        if not starts:
            sys.exit("目印が見つかりませんでした。記録中に /function ...:start で再生しましたか？\n"
                     "  ReplayMod で開いてランプが動き出す秒数を調べ、--t0 秒数 で指定してください")
        t0 = starts[-1]                               # 何回か再生した場合は最後の1回
        later = [e for e in ends if e > t0]
        if later:
            t_end = later[0]
        else:
            t_end = t0 + (n - 1) * frame_ms
            print("  ※ 終了の目印がないので、最後まで記録できていない可能性があります")
        print(f"  再生開始: 記録の {t0/1000:.2f}秒 / 最終コマ: {t_end/1000:.2f}秒")
        lag = (t_end - t0) / max(1, (n - 1) * frame_ms)
        if lag > 1.02:
            print(f"  ※ 記録中に処理落ちがありました（{lag:.2f}倍遅れ）。速度は自動で合わせます")

    # 動画の時刻 → 記録の時刻（処理落ちの分も含めて比例で合わせる）
    v_last = (n - 1) * video_frame
    rate = (t_end - t0) / v_last if v_last > 0 else rec
    tp = time_path([(0, t0), (video_len, t0 + video_len * rate)])

    cx, cz = info["cx"] + 0.5, info["cz"] + 0.5
    top = (cx, info["top_y"], cz)
    down = (180, 90, 0)
    low = (cx, info["low_y"], info["low_z"] + 0.5)

    timelines = {}
    timelines["top"] = [tp, pos_path([(0, top, down), (video_len, top, down)])]
    timelines["low"] = [tp, pos_path([(0, low, (180, 25, 0)), (video_len, low, (180, 25, 0))])]

    # 上昇: 近くで止まる → 最初速く、だんだんゆっくり上がる
    y0 = info["y1"] + 3
    hold = info["rise_hold"] * 1000
    rise = info["rise"] * 1000
    pts = [(0, (cx, y0, cz), down)]
    steps = max(2, int(rise / 1000 * 15))
    for i in range(steps + 1):
        u = i / steps
        y = info["top_y"] - (info["top_y"] - y0) * (0.004 ** u if i < steps else 0)
        pts.append((min(video_len - 1, hold + rise * u), (cx, y, cz), down))
    if pts[-1][0] < video_len:
        pts.append((video_len, top, down))
    # 時刻が重ならないように整理
    clean = []
    for p in pts:
        if not clean or p[0] > clean[-1][0]:
            clean.append(p)
    timelines["rise"] = [tp, pos_path(clean)]
    timelines[""] = timelines["top"]               # 開いたときに最初から入っているパス

    # 書き込み（元のファイルはバックアップ）
    bak = mcpr + ".bak"
    if not os.path.exists(bak):
        shutil.copy2(mcpr, bak)
        print(f"バックアップ: {bak}")
    tmp = mcpr + ".new"
    with zipfile.ZipFile(mcpr) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "timelines.json":
                continue
            with zin.open(item) as src, zout.open(item, "w") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        zout.writestr("timelines.json", json.dumps(timelines, ensure_ascii=False))
    os.replace(tmp, mcpr)

    print("完了: カメラパスを書き込みました（top / low / rise）")
    print(f"  完成動画の長さ: {video_len/1000:.2f}秒")
    print("  ReplayMod で記録を開くと「top（真上）」が入っています。")
    print("  ほかの視点は X キー（キーフレームリポジトリ）から low / rise を選んで Load")


def cmd_short(a):
    font = "C\\:/Windows/Fonts/meiryob.ttc"
    title = a.title.replace(":", "\\:").replace("'", "")
    sub = a.subtitle.replace(":", "\\:").replace("'", "")
    vf = (f"[0:v]scale=1080:810:force_original_aspect_ratio=increase,crop=1080:810,fps=30[top];"
          f"[1:v]scale=1080:608:force_original_aspect_ratio=increase,crop=1080:608,fps=30[low];"
          f"[top][low]vstack,pad=1080:1920:0:440:black,"
          f"drawtext=fontfile='{font}':text='{title}':fontcolor=white:fontsize=90:x=(w-tw)/2:y=150,"
          f"drawtext=fontfile='{font}':text='{sub}':fontcolor=0xF5D442:fontsize=70:x=(w-tw)/2:y=280[v]")
    cmd = ["ffmpeg", "-y", "-i", a.top, "-i", a.low]
    maps = ["-map", "[v]"]
    if a.audio:
        cmd += ["-ss", str(a.audio_start), "-i", a.audio]
        maps += ["-map", "2:a", "-c:a", "aac"]
    cmd += ["-filter_complex", vf] + maps + ["-shortest", "-c:v", "libx264", "-crf", "18",
                                             "-pix_fmt", "yuv420p", a.out]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)
    print(f"完成: {a.out}")


def main():
    p = argparse.ArgumentParser(description="ReplayMod 用カメラパス作成・ショート合成")
    sp = p.add_subparsers(dest="cmd", required=True)

    pp = sp.add_parser("paths", help="記録(.mcpr)にカメラパスを書き込む")
    pp.add_argument("mcpr", nargs="?", default=None, help="記録ファイル（省略で一番新しい記録）")
    pp.add_argument("--info", default=os.path.join("out", "replay_info.json"),
                    help="make_lamp_display.py が作る replay_info.json (default: out/replay_info.json)")
    pp.add_argument("--t0", type=float, default=None, help="再生開始の時刻（秒）を手で指定")

    ps = sp.add_parser("short", help="上下2本の動画を縦長ショートに合成する")
    ps.add_argument("top", help="上に置く動画（真上視点など）")
    ps.add_argument("low", help="下に置く動画（地面視点など）")
    ps.add_argument("--audio", default=None, help="音声ファイル（例: bad.mp3）")
    ps.add_argument("--audio-start", type=float, default=60.0, help="音声の開始秒 (default: 60)")
    ps.add_argument("--title", default="Bad Apple!!")
    ps.add_argument("--subtitle", default="赤石ランプで動かしてみた")
    ps.add_argument("--out", default="short.mp4")

    a = p.parse_args()
    if a.cmd == "paths":
        cmd_paths(a)
    else:
        cmd_short(a)


if __name__ == "__main__":
    main()
