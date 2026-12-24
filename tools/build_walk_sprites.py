# -*- coding: utf-8 -*-
"""用 Pillow 重排并重建三套 Q 版皮肤的侧向行走精灵图。

数据来源是同级 ``name_picker_skin/llm-pet/pets`` 里的原始 spritesheet。
生成结果写入 ``client/pets/pet_actions_*_chibi.webp``，不改动其他动作行。

重建约定（角色朝右；朝左的行由同一帧水平镜像得到）：

* DeepSeek / Claude：原始 8 帧本身就是一轮连续的步态采样，恢复
  落脚、支撑、蹬地、腾空的标准顺序，直接作为第 1 行烘焙进精灵图；
  运行时不再依靠 frame_order 跳跃取帧。
* Kimi：原表只有“双腿跨开落地”和“单腿高抬膝”两类轮廓在交替，
  第 8 帧之前已是同一循环的重复。新的行走行只保留大跨步落地帧
  0、2、4、6，并采用 on-twos（每个关键姿态连续 2 帧）重建 8 列：
  0,0,2,2,4,4,6,6。这样抬膝由 90° 降到普通迈步的摆幅，身体不再
  每帧上下弹 6px；落地帧之间用连续两帧的停顿形成自然的重心转移。

用法（在仓库根目录执行）::

    python name_picker/tools/build_walk_sprites.py
    python name_picker/tools/build_walk_sprites.py --source-root <llm-pet/pets 路径>

依赖仅 Pillow；输出 alpha 保持透明，WebP 使用 quality=90 / method=6。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

CELL_W, CELL_H = 192, 208
COLS, ROWS = 8, 9

# 原始 skin id -> (原始朝右行走行中取的帧下标, 每个关键姿态连续展示的帧数)
WALK_RECIPES = {
    "deepseek-chibi": ([0, 1, 2, 3, 4, 5, 6, 7], 1),
    "claude-chibi": ([0, 1, 2, 3, 4, 5, 6, 7], 1),
    "kimi-chibi": ([0, 2, 4, 6], 2),
}


def slice_cell(sheet: Image.Image, col: int, row: int) -> Image.Image:
    return sheet.crop((col * CELL_W, row * CELL_H,
                       (col + 1) * CELL_W, (row + 1) * CELL_H))


def build_walk_frames(sheet: Image.Image, order, hold: int) -> list[Image.Image]:
    """从原始第 1 行（朝右）取关键姿态，重建恰好 8 个朝右行走帧。"""
    output = []
    for index in order:
        pose = slice_cell(sheet, index, 1)
        output.extend(pose.copy() for _ in range(hold))
    if len(output) != COLS:
        raise ValueError(f"关键帧展开后应有 {COLS} 帧，实际 {len(output)} 帧")
    return output


def rebuild_sheet(source: Image.Image, right_frames: list[Image.Image]) -> Image.Image:
    """写回完整的 8×9 动作表：仅替换第 1、2 行行走动作。"""
    if source.size != (COLS * CELL_W, ROWS * CELL_H):
        raise ValueError(f"原始动作表尺寸异常: {source.size}")
    result = Image.new("RGBA", source.size, (0, 0, 0, 0))
    for row in range(ROWS):
        for col in range(COLS):
            if row == 1:
                frame = right_frames[col]
            elif row == 2:
                # 朝左的原画不再使用有瑕疵的旧行走行，而是朝右新帧的精确镜像。
                frame = right_frames[col].transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            else:
                frame = slice_cell(source, col, row)
            result.paste(frame, (col * CELL_W, row * CELL_H))
    return result


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-root",
        type=Path,
        default=project_root.parent / "name_picker_skin" / "llm-pet" / "pets",
        help="llm-pet 的原始 pets 目录（含各皮肤 spritesheet.webp）",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=project_root / "client" / "pets",
        help="生成的客户端 pets 素材目录",
    )
    parser.add_argument("--quality", type=int, default=90, help="输出 WebP 质量")
    args = parser.parse_args()

    for skin_id, (order, hold) in WALK_RECIPES.items():
        source_path = args.source_root / skin_id / "spritesheet.webp"
        output_path = args.output_root / f"pet_actions_{skin_id.replace('-', '_')}.webp"
        with Image.open(source_path) as raw:
            original = raw.convert("RGBA")
        right = build_walk_frames(original, order, hold)
        rebuilt = rebuild_sheet(original, right)
        rebuilt.save(output_path, format="WEBP", quality=args.quality, method=6)
        print(f"{skin_id}: {source_path} -> {output_path} ({output_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
