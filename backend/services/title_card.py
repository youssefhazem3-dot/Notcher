from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.services.ffmpeg_locator import FONTS_DIR
from backend.services.language import detect_language


def _shape_rtl_line(text: str) -> str:
    """Reshape & reorder Arabic/RTL text so Pillow draws connected right-to-left glyphs cleanly."""
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        reshaped = arabic_reshaper.reshape(text)
        return get_display(reshaped)
    except Exception:
        return text


def _load_font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = FONTS_DIR / filename
    if path.exists():
        try:
            return ImageFont.truetype(str(path), size=size)
        except Exception:
            pass
    for fallback in ("Inter-Bold.ttf", "Montserrat-Bold.ttf", "Cairo-Bold.ttf"):
        fp = FONTS_DIR / fallback
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _wrap_title_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    is_rtl: bool,
) -> list[str]:
    words = text.strip().split()
    if not words:
        return []

    lines: list[str] = []
    cur: list[str] = []

    for w in words:
        candidate = " ".join([*cur, w])
        measured = _shape_rtl_line(candidate) if is_rtl else candidate
        bbox = draw.textbbox((0, 0), measured, font=font)
        line_w = bbox[2] - bbox[0]
        if cur and line_w > max_width:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def render_reddit_title_card(
    title: str,
    width: int,
    height: int,
    dest_path: Path,
    author_handle: str = "Notcher",
) -> Path:
    """
    Render a crisp, high-DPI transparent RGBA PNG with a classic Reddit story card
    centered over the target (width x height) video canvas.
    Supports both LTR and Arabic/RTL titles automatically.
    """
    clean_title = " ".join(title.strip().split())
    lang = detect_language(clean_title)
    is_rtl = lang.rtl

    # 2x supersampling for razor-sharp anti-aliased edges, icons, and typography
    ss = 2
    W, H = width * ss, height * ss
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    aspect = width / max(height, 1)
    if aspect < 0.85:
        card_w = int(W * 0.86)
    elif aspect > 1.25:
        card_w = int(W * 0.56)
    else:
        card_w = int(W * 0.76)

    pad_x = int(card_w * 0.055)
    pad_y = int(card_w * 0.048)
    radius = int(card_w * 0.042)
    content_w = card_w - 2 * pad_x

    # Adaptive title font size (shrinks gracefully for longer titles)
    base_title_px = max(24, int(card_w * 0.052))
    if len(clean_title) > 95:
        base_title_px = int(base_title_px * 0.82)
    elif len(clean_title) > 55:
        base_title_px = int(base_title_px * 0.90)

    title_font_file = "Cairo-Bold.ttf" if lang.script == "arabic" else "Inter-Bold.ttf"
    header_font_file = "Inter-Bold.ttf"
    meta_font_file = "Inter-Bold.ttf"

    title_font = _load_font(title_font_file, base_title_px)
    header_font = _load_font(header_font_file, max(18, int(card_w * 0.036)))
    meta_font = _load_font(meta_font_file, max(16, int(card_w * 0.031)))

    probe_draw = ImageDraw.Draw(canvas)
    raw_lines = _wrap_title_lines(probe_draw, clean_title, title_font, content_w, is_rtl)
    if len(raw_lines) > 5:
        title_font = _load_font(title_font_file, max(20, int(base_title_px * 0.82)))
        raw_lines = _wrap_title_lines(probe_draw, clean_title, title_font, content_w, is_rtl)

    shaped_lines = [_shape_rtl_line(ln) if is_rtl else ln for ln in raw_lines]

    # Measure vertical heights
    avatar_d = max(44, int(card_w * 0.095))
    header_gap = int(card_w * 0.034)
    line_h = int(base_title_px * (1.42 if lang.script == "arabic" else 1.32))
    title_block_h = max(line_h, len(shaped_lines) * line_h)
    footer_gap = int(card_w * 0.038)
    footer_h = max(28, int(card_w * 0.052))

    card_h = pad_y + avatar_d + header_gap + title_block_h + footer_gap + footer_h + pad_y
    card_x = (W - card_w) // 2
    card_y = (H - card_h) // 2

    # 1) Soft drop shadow underneath card
    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    shadow_offset_y = max(8, int(card_w * 0.016))
    s_draw.rounded_rectangle(
        [card_x, card_y + shadow_offset_y, card_x + card_w, card_y + card_h + shadow_offset_y],
        radius=radius,
        fill=(0, 0, 0, 128),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=max(12, int(card_w * 0.025))))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    # 2) Crisp White Card body with subtle border
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [card_x, card_y, card_x + card_w, card_y + card_h],
        radius=radius,
        fill=(255, 255, 255, 250),
        outline=(228, 228, 231, 255),
        width=max(2, ss),
    )

    # 3) Header row: Avatar + Handle + Verified Check + Reddit-style mini award dots
    header_y = card_y + pad_y
    if is_rtl:
        av_x = card_x + card_w - pad_x - avatar_d
    else:
        av_x = card_x + pad_x

    # Orange-red Reddit story avatar circle (#FF4500)
    draw.ellipse([av_x, header_y, av_x + avatar_d, header_y + avatar_d], fill=(255, 69, 0, 255))
    # Minimalist white snoo-inspired head + ears inside avatar
    cx = av_x + avatar_d / 2
    cy = header_y + avatar_d / 2
    head_rx = avatar_d * 0.30
    head_ry = avatar_d * 0.22
    draw.ellipse([cx - head_rx, cy - head_ry * 0.65, cx + head_rx, cy + head_ry * 1.35], fill=(255, 255, 255, 255))
    ear_r = avatar_d * 0.09
    draw.ellipse([cx - head_rx - ear_r * 0.6, cy - ear_r * 0.2, cx - head_rx + ear_r * 1.1, cy + ear_r * 1.5], fill=(255, 255, 255, 255))
    draw.ellipse([cx + head_rx - ear_r * 1.1, cy - ear_r * 0.2, cx + head_rx + ear_r * 0.6, cy + ear_r * 1.5], fill=(255, 255, 255, 255))
    # Antenna
    ant_w = max(2, int(avatar_d * 0.055))
    draw.line([(cx, cy - head_ry * 0.65), (cx + avatar_d * 0.12, cy - avatar_d * 0.30)], fill=(255, 255, 255, 255), width=ant_w)
    ant_r = avatar_d * 0.075
    draw.ellipse(
        [cx + avatar_d * 0.12 - ant_r, cy - avatar_d * 0.30 - ant_r, cx + avatar_d * 0.12 + ant_r, cy - avatar_d * 0.30 + ant_r],
        fill=(255, 255, 255, 255),
    )
    # Eyes
    eye_r = avatar_d * 0.06
    eye_dx = avatar_d * 0.12
    eye_y = cy + avatar_d * 0.05
    draw.ellipse([cx - eye_dx - eye_r, eye_y - eye_r, cx - eye_dx + eye_r, eye_y + eye_r], fill=(255, 69, 0, 255))
    draw.ellipse([cx + eye_dx - eye_r, eye_y - eye_r, cx + eye_dx + eye_r, eye_y + eye_r], fill=(255, 69, 0, 255))

    # Username + verified badge + award dots
    name_gap = int(card_w * 0.025)
    name_bbox = draw.textbbox((0, 0), author_handle, font=header_font)
    name_w = name_bbox[2] - name_bbox[0]
    name_h = name_bbox[3] - name_bbox[1]

    badge_d = int(name_h * 0.92)
    award_r = max(5, int(avatar_d * 0.13))
    award_colors = [
        (245, 158, 11, 255),  # Gold
        (56, 189, 248, 255),  # Diamond blue
        (244, 63, 94, 255),   # Heart rose
        (16, 185, 129, 255),  # Emerald
        (168, 85, 247, 255),  # Purple
    ]

    name_y = header_y + int(avatar_d * 0.10)
    awards_y = header_y + int(avatar_d * 0.62)

    if is_rtl:
        name_x = av_x - name_gap - name_w
        draw.text((name_x, name_y), author_handle, font=header_font, fill=(17, 24, 39, 255))
        bx = name_x - int(name_gap * 0.65) - badge_d
        by = name_y + int(name_h * 0.08)
        draw.ellipse([bx, by, bx + badge_d, by + badge_d], fill=(29, 155, 240, 255))
        draw.line(
            [(bx + badge_d * 0.26, by + badge_d * 0.52), (bx + badge_d * 0.44, by + badge_d * 0.70), (bx + badge_d * 0.76, by + badge_d * 0.34)],
            fill=(255, 255, 255, 255),
            width=max(2, int(badge_d * 0.14)),
        )
        for idx, col in enumerate(award_colors):
            ax = av_x - name_gap - (idx + 1) * int(award_r * 2.45)
            draw.ellipse([ax, awards_y, ax + award_r * 2, awards_y + award_r * 2], fill=col)
    else:
        name_x = av_x + avatar_d + name_gap
        draw.text((name_x, name_y), author_handle, font=header_font, fill=(17, 24, 39, 255))
        bx = name_x + name_w + int(name_gap * 0.55)
        by = name_y + int(name_h * 0.08)
        draw.ellipse([bx, by, bx + badge_d, by + badge_d], fill=(29, 155, 240, 255))
        draw.line(
            [(bx + badge_d * 0.26, by + badge_d * 0.52), (bx + badge_d * 0.44, by + badge_d * 0.70), (bx + badge_d * 0.76, by + badge_d * 0.34)],
            fill=(255, 255, 255, 255),
            width=max(2, int(badge_d * 0.14)),
        )
        for idx, col in enumerate(award_colors):
            ax = name_x + idx * int(award_r * 2.45)
            draw.ellipse([ax, awards_y, ax + award_r * 2, awards_y + award_r * 2], fill=col)

    # 4) Main bold title text
    text_y = header_y + avatar_d + header_gap
    for ln in shaped_lines:
        lb = draw.textbbox((0, 0), ln, font=title_font)
        lw = lb[2] - lb[0]
        tx = (card_x + card_w - pad_x - lw) if is_rtl else (card_x + pad_x)
        draw.text((tx, text_y), ln, font=title_font, fill=(15, 23, 42, 255))
        text_y += line_h

    # 5) Bottom Reddit-style engagement footer (Heart/Upvote 99+, Comment 99+, Share)
    fy = card_y + card_h - pad_y - footer_h + int(footer_h * 0.18)
    muted = (107, 114, 128, 255)
    icon_s = int(footer_h * 0.58)
    stroke = max(2, int(icon_s * 0.12))

    # Upvote arrow + 99+
    ux = card_x + pad_x
    draw.polygon(
        [
            (ux + icon_s * 0.5, fy),
            (ux + icon_s, fy + icon_s * 0.55),
            (ux + icon_s * 0.68, fy + icon_s * 0.55),
            (ux + icon_s * 0.68, fy + icon_s),
            (ux + icon_s * 0.32, fy + icon_s),
            (ux + icon_s * 0.32, fy + icon_s * 0.55),
            (ux, fy + icon_s * 0.55),
        ],
        outline=muted,
        width=stroke,
    )
    draw.text((ux + icon_s + int(card_w * 0.014), fy + int(icon_s * 0.05)), "99+", font=meta_font, fill=muted)

    # Comment bubble + 99+
    cm_x = ux + int(card_w * 0.19)
    draw.rounded_rectangle([cm_x, fy + int(icon_s * 0.06), cm_x + icon_s, fy + int(icon_s * 0.78)], radius=max(4, icon_s // 5), outline=muted, width=stroke)
    draw.polygon(
        [(cm_x + icon_s * 0.22, fy + icon_s * 0.76), (cm_x + icon_s * 0.12, fy + icon_s), (cm_x + icon_s * 0.45, fy + icon_s * 0.76)],
        fill=muted,
    )
    draw.text((cm_x + icon_s + int(card_w * 0.014), fy + int(icon_s * 0.05)), "99+", font=meta_font, fill=muted)

    # Right-side Share label + arrow
    share_label = "Share"
    sb = draw.textbbox((0, 0), share_label, font=meta_font)
    sw = sb[2] - sb[0]
    sx = card_x + card_w - pad_x - sw
    draw.text((sx, fy + int(icon_s * 0.05)), share_label, font=meta_font, fill=muted)

    # Downsample 2x -> 1x with Lanczos for crisp anti-aliasing
    final_img = canvas.resize((width, height), Image.Resampling.LANCZOS)
    final_img.save(str(dest_path), format="PNG")
    return dest_path
