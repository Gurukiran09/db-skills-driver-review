"""Deskew the DB Skills grid and crop form values for independent local OCR."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps


def deskew(image):
    sample = image.resize((620, round(image.height * 620 / image.width)))
    def strength(angle):
        pixels = np.asarray(sample.rotate(angle, fillcolor=255), dtype=np.float32)
        profile = 255 - pixels[140:760, 100:500].mean(axis=1)
        return np.sort(profile)[-24:].sum()
    angle = max(range(-8, 9), key=strength)
    if angle:
        angle += max((-0.5, -0.25, 0, 0.25, 0.5), key=lambda delta: strength(angle + delta))
    return image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255) if angle else image


def save_crops(source, destination):
    with Image.open(source) as original:
        image = deskew(original.convert("L"))
    width, height = image.size
    if not 1.36 <= height / width <= 1.46:
        return
    sample = image.resize((620, round(height * 620 / width)))
    pixels = np.asarray(sample, dtype=np.float32)
    profile = 255 - pixels[:, 115:510].mean(axis=1)
    anchors = [max(range(target - 6, target + 7), key=lambda y: profile[y])
               for target in [157 + 55 * index for index in range(11)]]
    # Only use the positional template when the expected grid is visible.
    if sum(profile[y] >= 19 for y in anchors) < 9:
        candidates = (
            [max(range(y - 3, y + 4), key=lambda position: profile[position])
             for y in (round(start + step * index / 4) for index in range(11))]
            for start in range(145, 171) for step in range(216, 230)
        )
        anchors = max(candidates, key=lambda rows: sum(profile[y] for y in rows))
        if sum(profile[y] >= 19 for y in anchors) < 9:
            return
    destination.mkdir(parents=True, exist_ok=True)
    scale = width / 620
    for index, top in enumerate(anchors[1:]):
        box = tuple(round(value * scale) for value in (51, top + 23, 505, top + 45))
        crop = ImageOps.autocontrast(image.crop(box), cutoff=0.25)
        path = destination / f"field-{index}.png"
        ImageOps.expand(crop, border=16, fill=255).save(path)
        ink_rows = np.asarray(crop) < 155
        columns = ink_rows.sum(axis=0)
        content = np.flatnonzero((columns >= 5) & (columns < crop.height * 0.85))
        if len(content) > 10:
            left, right = max(0, content[0] - 8), min(crop.width, content[-1] + 9)
            enhanced = crop.crop((left, 0, right, crop.height)).filter(
                ImageFilter.UnsharpMask(radius=5, percent=260, threshold=3)
            )
            ImageOps.expand(enhanced, 20, fill=255).save(destination / f"alt-{index}.png")
        if index == 7:
            ink = np.asarray(crop)[10:-9] < 110
            occupied = np.any(ink, axis=0) & (ink.mean(axis=0) < 0.85)
            starts = np.flatnonzero(np.diff(np.r_[False, occupied].astype(int)) == 1)
            ends = np.flatnonzero(np.diff(np.r_[occupied, False].astype(int)) == -1)
            glyphs = [(a, b) for a, b in zip(starts, ends) if b - a >= 7]
            if len(glyphs) < 11:
                continue
            first_width = glyphs[0][1] - glyphs[0][0]
            prefix_count = 1 if 65 <= first_width <= 100 else 2
            prefix_start = glyphs[0][0]
            prefix_end = glyphs[prefix_count - 1][1]
            next_start = glyphs[prefix_count][0]
            boundaries = [
                (end, next_left) for (_, end), (next_left, _) in zip(glyphs, glyphs[1:])
                if 118 <= end - prefix_start <= 197 and 17 <= next_left - end <= 78
            ]
            if 60 <= prefix_end - prefix_start <= 110 and next_start - prefix_end >= 2:
                split = (next_start + prefix_end) // 2
            elif boundaries:
                end, _ = max(boundaries, key=lambda gap: gap[1] - gap[0])
                center = round(prefix_start + 0.55 * (end - prefix_start))
                split = min(range(center - 5, center + 6), key=lambda x: ink[:, x].sum())
            else:
                continue
            if split:
                for name, left, right in [("prefix", max(0, prefix_start - 5), split),
                                          ("digits", split, glyphs[-1][1] + 5)]:
                    part = crop.crop((left, 0, min(right, crop.width), crop.height))
                    ImageOps.expand(part, 22, fill=255).save(destination / f"licence-{name}.png")
                if boundaries:
                    region_end, serial_start = max(boundaries, key=lambda gap: gap[1] - gap[0])
                    break_at = (region_end + serial_start) // 2
                    for name, left, right in [("region", split, break_at),
                                              ("serial", break_at, glyphs[-1][1] + 5)]:
                        part = crop.crop((left, 0, min(right, crop.width), crop.height))
                        ImageOps.expand(part, 22, fill=255).save(destination / f"licence-{name}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path)
    args = parser.parse_args()
    for form in sorted(args.images.glob("driver-*/form.png")):
        save_crops(form, form.parent / "form-fields")


if __name__ == "__main__":
    main()
