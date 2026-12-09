#!/usr/bin/env -S PYTHONPATH=../../../tools/extract-utils python3
#
# SPDX-FileCopyrightText: 2016 The CyanogenMod Project
# SPDX-FileCopyrightText: 2017-2024 The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
#

from extract_utils.fixups_lib import (
    lib_fixups,
    lib_fixups_user_type,
)
from extract_utils.fixups_blob import (
    apktool_path,
    blob_fixup,
    blob_fixups_user_type,
    java_path,
)
from extract_utils.main import (
    ExtractUtils,
    ExtractUtilsModule,
)
from extract_utils.utils import run_cmd
from hashlib import sha256
from pathlib import Path
import glob
import re
import shutil

APSCLIENT_STOCK_SHA256 = '559cd5e9fc533cbce3cc3390cecad74127167daaf3e964e0cec424fcbc3eff9c'
APSCLIENT_PATCHED_SHA256 = '035e700948d392be9471ea91afcbb0082863f5c53394480086f004265b7f6d5f'
APSCLIENT_HEIF_DLOPEN_TARGETS = (
    (0x4F418, b'libHeifEncoderWrapper.so', b'xibHeifEncoderWrapper.so'),
    (0x4BE60, b'libNativeWinBuffExchange.so', b'xibNativeWinBuffExchange.so'),
)


def lib_fixup_system_ext_suffix(lib: str, partition: str, *args, **kwargs):
    """
    Mirrors lib_to_package_fixup_system_ext_variants from the old setup-makefiles.sh.
    These libs exist as system_ext variants and need a _system_ext suffix
    when pulled from that partition.
    """
    if partition != 'system_ext':
        return None

    system_ext_libs = {
        'libSuperTextWrapper',
        'libXDocProcessSDK',
        'libYTCommon',
        'libmpbase',
        'libextendfile',
    }

    return f'{lib}_system_ext' if lib in system_ext_libs else None


def _noop_smali_method(data: str, signature: str) -> str:
    return re.sub(
        rf'(?ms)^\.method {re.escape(signature)}\n.*?^\.end method',
        f'.method {signature}\n'
        '    .locals 0\n'
        '\n'
        '    return-void\n'
        '.end method',
        data,
    )

def _replace_smali_method(data: str, signature: str, body: str) -> str:
    return re.sub(
        rf'(?ms)^\.method {re.escape(signature)}\n.*?^\.end method',
        f'.method {signature}\n{body}.end method',
        data,
    )

def _empty_map_smali_body() -> str:
    return (
        '    .locals 1\n'
        '\n'
        '    invoke-static {}, Ljava/util/Collections;->emptyMap()Ljava/util/Map;\n'
        '\n'
        '    move-result-object v0\n'
        '\n'
        '    return-object v0\n'
    )

def blob_fixup_apktool_unpack_src(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    run_cmd([
        java_path,
        '-Xmx8g',
        '-jar',
        apktool_path,
        'd',
        file_path,
        '-o',
        tmp_dir,
        '-f',
        '--no-res',
    ])

def blob_fixup_apktool_unpack_full(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    run_cmd([
        java_path,
        '-Xmx8g',
        '-jar',
        apktool_path,
        'd',
        file_path,
        '-o',
        tmp_dir,
        '-f',
    ])

def blob_fixup_apktool_unpack_manifest(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    run_cmd([
        java_path,
        '-Xmx8g',
        '-jar',
        apktool_path,
        'd',
        file_path,
        '-o',
        tmp_dir,
        '-f',
        '-s',
    ])

def blob_fixup_opluscamera_font(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # OEM camera font-NPE neutralizer. The TypeFaceUtil static
    # a(Context)->Typeface path reads OEM font framework state that is absent
    # on LineageOS; return Typeface.DEFAULT instead.
    if tmp_dir is None:
        return

    signature = 'public static a(Landroid/content/Context;)Landroid/graphics/Typeface;'
    body = (
        '    .locals 1\n'
        '\n'
        '    sget-object v0, Landroid/graphics/Typeface;->DEFAULT:Landroid/graphics/Typeface;\n'
        '\n'
        '    return-object v0\n'
    )

    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if '"TypeFaceUtil"' not in data or f'.method {signature}' not in data:
            continue
        fixed = _replace_smali_method(data, signature, body)
        if fixed != data:
            smali.write_text(fixed, encoding='utf-8')
        return

def blob_fixup_opluscamera_blur_seginit_guard(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Portrait blur initialization can fail when the OEM segmentation stack is
    # incomplete. The app normally dereferences the returned int[] without a
    # null check, crashing on front-camera portrait. Treat a null segInit()
    # result as an unavailable blur engine instead.
    if tmp_dir is None:
        return

    def find_smali(*needles):
        for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
            data = smali.read_text(encoding='utf-8', errors='ignore')
            if all(needle in data for needle in needles):
                return smali, data
        return None, None

    process_smali = data = None
    for candidate in Path(tmp_dir).glob("smali*/**/b.smali"):
        candidate_data = candidate.read_text(encoding="utf-8", errors="ignore")
        if all(needle in candidate_data for needle in (
                "/etc/camera/singleblur/personseg.bin",
                "Lcom/oplus/ocs/camera/OplusBlurPreviewHelper;->segInit",
                "sput-object",
        )):
            process_smali, data = candidate, candidate_data
            break
    if process_smali is None:
        process_smali, data = find_smali(
            "/etc/camera/singleblur/personseg.bin",
            "Lcom/oplus/ocs/camera/OplusBlurPreviewHelper;->segInit",
            "sput-object",
        )
    if process_smali is None:
        raise ValueError('OplusCamera blur segInit process smali not found')

    fixed, count = re.subn(
        r"(?s)(    invoke-virtual/range \{v1 \.\. v7\}, Lcom/oplus/ocs/camera/OplusBlurPreviewHelper;->segInit\(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;II\)\[I.*?"
        r"    move-result-object v0.*?"
        r"    sput-object v0, L[^;]+;->\w+:\[I)",
        r'\1'
        '\n\n'
        '    if-nez v0, :cond_codex_blur_seginit_ok\n'
        '\n'
        '    monitor-exit v10\n'
        '\n'
        '    return v12\n'
        '\n'
        '    :cond_codex_blur_seginit_ok',
        data,
        count=1,
    )
    if count != 1:
        raise ValueError(f'OplusCamera blur segInit guard patch point not found in {process_smali}')
    process_smali.write_text(fixed, encoding='utf-8')

    texture_smali = next(Path(tmp_dir).glob('smali*/wb/k.smali'), None)
    if texture_smali is not None:
        data = texture_smali.read_text(encoding='utf-8', errors='ignore')
    else:
        texture_smali, data = find_smali(
            'initSegForSizeChange, segInit, cost: ',
            'Lcom/oplus/ocs/camera/OplusBlurPreviewHelper;->segInit',
            'sput-object',
        )
    if texture_smali is None or 'initSegForSizeChange, segInit, cost: ' not in data:
        raise ValueError('OplusCamera blur initSegForSizeChange smali not found')

    fixed, count = re.subn(
        r'(?s)(invoke-virtual/range \{v3 \.\. v9\}, Lcom/oplus/ocs/camera/OplusBlurPreviewHelper;->segInit\(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;II\)\[I.*?'
        r'move-result-object p0.*?'
        r'sput-object p0, L[^;]+;->\w+:\[I)',
        r'\1'
        '\n\n'
        '    if-nez p0, :cond_codex_blur_size_seginit_ok\n'
        '\n'
        '    return-void\n'
        '\n'
        '    :cond_codex_blur_size_seginit_ok',
        data,
        count=1,
    )
    if count != 1:
        raise ValueError(f'OplusCamera blur size segInit guard patch point not found in {texture_smali}')
    texture_smali.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_aac_stereo(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # OplusRecord feeds the camera encoder as stereo on macanc/macan, but this
    # APK can configure the ordinary AAC MediaFormat as mono for depth/video.
    # Stagefright then trims every other AAC input buffer as overlapping
    # timestamps, producing slow/robotic audio. Keep OZO paths unchanged and
    # only force the ordinary AAC encoder MediaFormat channel count to stereo.
    if tmp_dir is None:
        return

    root = Path(tmp_dir)

    codec_smali = codec_data = None
    preferred_paths = (
        'smali*/qj/j.smali',
        'smali*/ak/l.smali',
    )
    for pattern in preferred_paths:
        for smali in root.glob(pattern):
            data = smali.read_text(encoding='utf-8', errors='ignore')
            if '.source "CameraMediaCodec.java"' in data and '"audio/mp4a-latm"' in data:
                codec_smali, codec_data = smali, data
                break
        if codec_smali is not None:
            break
    if codec_smali is None:
        for smali in root.glob('smali*/**/*.smali'):
            data = smali.read_text(encoding='utf-8', errors='ignore')
            if '.source "CameraMediaCodec.java"' in data and '"audio/mp4a-latm"' in data:
                codec_smali, codec_data = smali, data
                break
    if codec_smali is None:
        raise ValueError('OplusCamera CameraMediaCodec smali not found')
    if ':codex_aac_stereo_done' in codec_data:
        return

    fixed = codec_data
    replacements = [
        (
            r"(    :cond_4\n)"
            r"(    invoke-static \{v\d+, v\d+, (?P<aac_ch1>v\d+)\}, Landroid/media/MediaFormat;->createAudioFormat\(Ljava/lang/String;II\)Landroid/media/MediaFormat;\n)",
            r"\1    const/4 \g<aac_ch1>, 0x2\n\n\2",
        ),
        (
            r"(    :cond_9\n"
            r"    move-object/from16 v\d+, v\d+\n\n"
            r"(?:    \.line \d+\n)+)"
            r"(    invoke-static \{v\d+, v1, (?P<aac_ch2>v\d+)\}, Landroid/media/MediaFormat;->createAudioFormat\(Ljava/lang/String;II\)Landroid/media/MediaFormat;\n)",
            r"\1    const/4 \g<aac_ch2>, 0x2\n\n\2",
        ),
        (
            r"(    :cond_d\n)"
            r"(    invoke-static \{v\d+, v1, (?P<aac_ch3>v\d+)\}, Landroid/media/MediaFormat;->createAudioFormat\(Ljava/lang/String;II\)Landroid/media/MediaFormat;\n)",
            r"\1    const/4 \g<aac_ch3>, 0x2\n\n\2",
        ),
    ]

    for pattern, replacement in replacements:
        fixed, count = re.subn(pattern, replacement, fixed, count=1)
        if count != 1:
            raise ValueError(f'OplusCamera AAC stereo patch point not found in {codec_smali}')

    fixed += '\n# :codex_aac_stereo_done\n'

    codec_smali.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_settings_watermark(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # The viewfinder watermark switches belong to the AI master watermark,
    # which picks its style in the OPlus Gallery editor. This ROM does not
    # ship that app, so the switches never worked. Turn the AI master
    # watermark off: the switches go away, as on COS 16, and the Settings
    # watermark covers photos and videos.
    #
    # CameraConfig reads overrides (override_config_data) into a map that
    # takes precedence over the encrypted oplus_camera_config, and stock
    # already hardcodes one override there once the config is initialized.
    # Add ours next to it, so it also holds after the app data is cleared.
    if tmp_dir is None:
        return

    root = Path(tmp_dir)
    config = next(root.glob('smali*/com/oplus/camera/configure/CameraConfig.smali'), None)
    if config is None:
        raise ValueError('OplusCamera CameraConfig smali not found')
    data = config.read_text(encoding='utf-8')
    key = 'com.oplus.camera.support.ai.master.watermark'
    if f'"{key}"' in data:
        raise ValueError(f'OplusCamera CameraConfig already mentions {key}')

    method = re.search(
        r'(?ms)^(\.method public static \w+\(\)V\n    \.(?:locals|registers) \d+\n)'
        r'((?:(?!^\.end method).)*?'
        r'    sget-object v\d+, (Lcom/oplus/camera/configure/CameraConfig;->\w+:Ljava/util/concurrent/ConcurrentHashMap;)\n'
        r'(?:(?!^\.end method).)*?"com\.oplus\.camera\.feature\.delay\.init\.support"'
        r'(?:(?!^\.end method).)*?^\.end method)',
        data,
    )
    if method is None:
        raise ValueError('OplusCamera CameraConfig override hook not found')
    if not re.search(r'\.(?:locals|registers) ([3-9]|\d\d)', method.group(1)):
        raise ValueError('OplusCamera CameraConfig override hook has too few registers')
    override = (
        f'    sget-object v0, {method.group(3)}\n\n'
        f'    const-string v1, "{key}"\n\n'
        '    const-string v2, "false"\n\n'
        '    invoke-virtual {v0, v1, v2}, Ljava/util/concurrent/ConcurrentHashMap;->'
        'put(Ljava/lang/Object;Ljava/lang/Object;)Ljava/lang/Object;\n\n'
    )
    data = data[:method.start(2)] + override + data[method.start(2):]
    config.write_text(data, encoding='utf-8')

    # The Settings page defaults the watermark position to a translated label
    # ("Top right" in English) instead of one of its values, so a fresh data
    # directory stores a position the watermark creator does not know and the
    # watermark lands in the center. Use the value the label resource is named
    # after.
    positions = (
        'upper_left_corner',
        'bottom_left_corner',
        'center',
        'upper_right_corner',
        'bottom_right_corner',
    )
    label = r'"@string/camera_setting_watermark_location_names_(\w+?)"'
    for xml in root.glob('res/xml*/*.xml'):
        data = xml.read_text(encoding='utf-8')
        if 'pref_watermark_position_key' not in data:
            continue
        fixed = re.sub(
            r'(<[^<>]*android:key="pref_watermark_position_key"[^<>]*?\w+:defaultValue=)' + label,
            lambda m: f'{m.group(1)}"{m.group(2)}"' if m.group(2) in positions else m.group(0),
            data,
        )
        fixed = re.sub(
            r'(<[^<>]*?\w+:defaultValue=)' + label + r'([^<>]*android:key="pref_watermark_position_key")',
            lambda m: f'{m.group(1)}"{m.group(2)}"{m.group(3)}' if m.group(2) in positions else m.group(0),
            fixed,
        )
        if fixed != data:
            xml.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_qr_mlkit(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # QR scanning without AIUnit. The domestic scanner round-trips every
    # preview frame to com.oplus.aiunit's scan plugin, which this ROM does
    # not ship, so it never recognises anything. COS 17 adds an export
    # scanner built on the ML Kit barcode library bundled in the APK
    # (offline, no GMS or AIUnit). QrCodeScannerFactory only picks it for
    # first_api_level >= 37 or with com.oplus.feature.qr.code.mlkit.support,
    # neither of which applies here, so force that feature on. The factory
    # still falls back to the domestic scanner if ML Kit fails to construct.
    #
    # Anchored on the .source name and feature string, not R8 names.
    if tmp_dir is None:
        return

    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if ('.source "QrCodeScannerFactory.java"' not in data
                or '"com.oplus.feature.qr.code.mlkit.support"' not in data):
            continue
        fixed, count = re.subn(
            r'(    const-string (v\d+), "com\.oplus\.feature\.qr\.code\.mlkit\.support"\n'
            r'(?:\n|    \.line \d+\n)*'
            r'    invoke-static \{\2, (v\d+), v\d+\}, '
            r'Lcom/oplus/camera/configure/CameraConfig;->\w+\(Ljava/lang/String;ZZ\)Z\n'
            r'(?:\n|    \.line \d+\n)*'
            r'    move-result (v\d+)\n)',
            r'\1\n    const/4 \4, 0x1\n',
            data,
            count=1,
        )
        if count != 1:
            raise ValueError(f'OplusCamera ML Kit QR feature check not found in {smali}')
        smali.write_text(fixed, encoding='utf-8')
        return

    raise ValueError('OplusCamera QrCodeScannerFactory smali not found')

def blob_fixup_opluscamera_third_party_gallery(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Drop the OEM gallery dependency for thumbnail preview. This mirrors the
    # upstream giulia camera-port approach: bypass the package availability
    # gate and launch a plain ACTION_VIEW intent with read permission.
    if tmp_dir is None:
        return

    smali = next(Path(tmp_dir).glob('smali*/com/oplus/camera/helper/GalleryHelper.smali'), None)
    if smali is None:
        raise ValueError('OplusCamera GalleryHelper smali not found')

    data = smali.read_text(encoding='utf-8', errors='ignore')

    # Register allocation changes between OplusCamera releases. Match the
    # gate by its call/signature and result flow instead of fixed registers,
    # and accept any obfuscated method name (u0 in COS 16, A0 in COS 17).
    availability_pattern = (
        r"(invoke-static \{v\d+, v\d+\}, "
        r"Lcom/oplus/camera/util/Util;->\w+\(Landroid/app/Activity;Ljava/lang/String;\)Z\n"
        r"(?:\n|    \.line \d+\n)*"
        r"    move-result (?P<gallery_result>v\d+)\n"
        r"(?:\n|    \.line \d+\n)*"
        # COS 17.0.1 hoists the zero constant above the call
        r"(?:    const/4 v\d+, 0x0\n"
        r"(?:\n|    \.line \d+\n)*)?)"
        r"    if-nez (?P=gallery_result), :cond_0\n"
    )
    data, availability_count = re.subn(
        availability_pattern,
        r"\1    goto :cond_0\n",
        data,
        count=1,
    )
    if availability_count != 1:
        raise ValueError("OplusCamera gallery availability gate patch point not found")

    q_body = (
        '    .locals 2\n'
        '    new-instance v0, Landroid/content/Intent;\n'
        '\n'
        '    const-string v1, "android.intent.action.VIEW"\n'
        '\n'
        '    invoke-direct {v0, v1}, Landroid/content/Intent;-><init>(Ljava/lang/String;)V\n'
        '\n'
        '    if-eqz p2, :cond_codex_gallery_image\n'
        '\n'
        '    const-string v1, "video/*"\n'
        '\n'
        '    goto :goto_codex_gallery_type\n'
        '\n'
        '    :cond_codex_gallery_image\n'
        '    const-string v1, "image/*"\n'
        '\n'
        '    :goto_codex_gallery_type\n'
        '    invoke-virtual {v0, p3, v1}, Landroid/content/Intent;->setDataAndType(Landroid/net/Uri;Ljava/lang/String;)Landroid/content/Intent;\n'
        '\n'
        '    const/4 v1, 0x1\n'
        '\n'
        '    invoke-virtual {v0, v1}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;\n'
        '\n'
        '    iget-object v1, p0, Lcom/oplus/camera/helper/GalleryHelper;->a:Landroid/app/Activity;\n'
        '\n'
        '    invoke-virtual {v1, v0}, Landroid/app/Activity;->startActivity(Landroid/content/Intent;)V\n'
        '\n'
        '    return-void\n'
    )
    # The thumbnail launcher is renamed between releases (q, then p): find it
    # by signature and its thumbnail_click event instead of by name.
    launcher = re.search(
        r'\.method public final (\w+)\(Landroid/content/Intent;ZLandroid/net/Uri;\)V\n'
        r'((?:(?!\.end method).)*?"thumbnail_click")',
        data,
        re.S,
    )
    if launcher is None:
        raise ValueError('OplusCamera GalleryHelper thumbnail launcher not found')
    fixed = _replace_smali_method(
        data, f'public final {launcher.group(1)}(Landroid/content/Intent;ZLandroid/net/Uri;)V', q_body)
    if fixed == data:
        raise ValueError('OplusCamera GalleryHelper thumbnail launcher replacement failed')

    smali.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_final_photo_preview(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Open the gallery only once the final JPEG exists: third-party galleries
    # cache the quick JPEG and stay blurry. A tap on a photo under 30 s old
    # waits until MediaScannerConnection scans it (only the final JPEG is
    # scanned), for 10 s at most, and is dropped if the camera loses focus.
    #
    # The camera also sets the final JPEG's mtime back to the quick one's (or
    # the capture time), so date_modified never changes and a gallery opened
    # some other way keeps the quick JPEG. Half a second after the first scan,
    # move the mtime one second later and scan once more.
    #
    # Must run after blob_fixup_opluscamera_third_party_gallery. Methods and
    # fields are found through stock log strings, not R8 names.
    if tmp_dir is None:
        return

    root = Path(tmp_dir)
    gallery = next(root.glob("smali*/com/oplus/camera/helper/GalleryHelper.smali"), None)
    if gallery is None:
        raise ValueError("OplusCamera GalleryHelper smali not found")
    folder = gallery.parent
    HELPER = "Lcom/oplus/camera/helper/GalleryHelper;"
    WAITER = "Lcom/oplus/camera/helper/FinalPhotoPreview;"
    SCAN = "Lcom/oplus/camera/helper/FinalPhotoPreview$Scan;"
    TOUCH = "Lcom/oplus/camera/helper/FinalPhotoPreview$Touch;"
    LISTENER = "Landroid/media/MediaScannerConnection$OnScanCompletedListener;"
    SCAN_SIG = f"(Landroid/content/Context;[Ljava/lang/String;[Ljava/lang/String;{LISTENER})V"
    REAL_SCAN = f"Landroid/media/MediaScannerConnection;->scanFile{SCAN_SIG}"
    ACTIVITY = "Landroid/app/Activity;"

    data = gallery.read_text(encoding='utf-8', errors='ignore')

    # Gallery launcher: (CameraManager$g, thumbnail, Z)Z, identified by its
    # "is original media saved" log. Its parameter types give us the thumbnail class.
    launcher = re.search(
        r'(?m)^\.method public final (\w+)\((L[^;]+;)(L[^;]+;)Z\)Z\n'
        r'((?:(?!^\.end method).)*?"is original media saved : ")',
        data, re.S | re.M)
    if launcher is None:
        raise ValueError("OplusCamera GalleryHelper gallery launcher not found")
    METHOD, CALLBACK, THUMB = launcher[1], launcher[2], launcher[3]
    SIGNATURE = f"({CALLBACK}{THUMB}Z)Z"

    # Thumbnail fields, anchored on stock code rather than R8 letters:
    #  uri   - the Uri field (only one in the class)
    #  mime  - compared with "video/mp4" inside the launcher
    #  saved - the boolean logged after "is original media saved : "
    #  date  - the long printed after "{mDate: " in toString
    thumb_file = next(root.glob(f"smali*/{THUMB[1:-1]}.smali"), None)
    if thumb_file is None:
        raise ValueError("OplusCamera thumbnail smali not found")
    thumb = thumb_file.read_text(encoding='utf-8', errors='ignore')
    URI = re.findall(r'(?m)^\.field public (\w+):Landroid/net/Uri;$', thumb)
    if len(URI) != 1:
        raise ValueError(f"OplusCamera thumbnail Uri field ambiguous: {URI}")
    URI = URI[0]
    MIME = re.search(r'iget-object v\d+, v\d+, ' + re.escape(THUMB) + r'->(\w+):Ljava/lang/String;\n'
                     r'(?:\s*\.line \d+\n|\s*\n)*\s*const-string v\d+, "video/mp4"',
                     data[launcher.start():data.index('.end method', launcher.start())])
    if MIME is None:
        raise ValueError("OplusCamera thumbnail mime field not found")
    MIME = MIME[1]
    SAVED = re.search(r'iget-boolean v\d+, v0, ' + re.escape(THUMB) + r'->(\w+):Z\n'
                      r'(?:\s*\.line \d+)*\s*new-instance v\d+, Ljava/lang/StringBuilder;\n'
                      r'(?:\s*\.line \d+)*\s*invoke-direct \{v\d+, v1\}', data)
    if SAVED is None:
        raise ValueError("OplusCamera thumbnail saved flag not found")
    SAVED = SAVED[1]
    DATE = re.search(r'const-string v\d+, "\{mDate: "\n(?:(?!\.end method).)*?iget-wide v\d+, p0, '
                     + re.escape(THUMB) + r'->(\w+):J', thumb, re.S)
    if DATE is None:
        raise ValueError("OplusCamera thumbnail date field not found")
    DATE = DATE[1]

    # 1. Gate the launcher.
    body_offset = data.index('    move-object/from16', launcher.end(3))
    entry = f'''
    move-object/from16 v0, p0
    move-object/from16 v1, p1
    move-object/from16 v2, p2
    move/from16 v3, p3
    iget-object v4, v0, {HELPER}->a:{ACTIVITY}
    invoke-static {{v4, v0, v1, v2, v3}}, {WAITER}->defer({ACTIVITY}{HELPER}{CALLBACK}{THUMB}Z)Z
    move-result v0
    if-eqz v0, :final_photo_ready
    const/4 v0, 0x1
    return v0
    :final_photo_ready
'''
    locals_ = re.search(r'\.locals (\d+)', data[launcher.start():body_offset])
    if locals_ is None or int(locals_[1]) < 5:
        raise ValueError('OplusCamera gallery launcher has too few locals for the gate')
    data = data[:body_offset] + entry + data[body_offset:]
    fields_offset = data.index('# direct methods')
    data = data[:fields_offset] + f'.field pendingFinalPhoto:{WAITER}\n\n' + data[fields_offset:]
    gallery.write_text(data, encoding='utf-8')

    # 2. Route every scanFile call through the wrapper.
    scan_sites = 0
    for smali in root.glob("smali*/**/*.smali"):
        text = smali.read_text(encoding='utf-8', errors='ignore')
        if REAL_SCAN not in text:
            continue
        scan_sites += text.count(REAL_SCAN)
        smali.write_text(text.replace(REAL_SCAN, f"{WAITER}->scanFile{SCAN_SIG}"), encoding='utf-8')
    if scan_sites == 0:
        raise ValueError("OplusCamera MediaScannerConnection.scanFile call sites not found")

    TAG = '"FinalPhotoPreview"'
    waiter = f'''.class public final {WAITER}
.super Ljava/lang/Object;
.implements Ljava/lang/Runnable;

.field private static final scanned:Ljava/util/Set;
.field private static opening:Z
.field static volatile context:Landroid/content/Context;

.field private activity:{ACTIVITY}
.field private gallery:{HELPER}
.field private callback:{CALLBACK}
.field private thumbnail:{THUMB}
.field private allowed:Z
.field private attempts:I

.method static constructor <clinit>()V
    .locals 1
    invoke-static {{}}, Ljava/util/concurrent/ConcurrentHashMap;->newKeySet()Ljava/util/concurrent/ConcurrentHashMap$KeySetView;
    move-result-object v0
    sput-object v0, {WAITER}->scanned:Ljava/util/Set;
    return-void
.end method

.method private constructor <init>()V
    .locals 0
    invoke-direct {{p0}}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public static scanFile{SCAN_SIG}
    .locals 1
    if-eqz p0, :scan
    invoke-virtual {{p0}}, Landroid/content/Context;->getApplicationContext()Landroid/content/Context;
    move-result-object v0
    if-eqz v0, :scan
    sput-object v0, {WAITER}->context:Landroid/content/Context;
    :scan
    new-instance v0, {SCAN}
    invoke-direct {{v0, p3}}, {SCAN}-><init>({LISTENER})V
    invoke-static {{p0, p1, p2, v0}}, {REAL_SCAN}
    return-void
.end method

.method static markScanned(Ljava/lang/String;Landroid/net/Uri;)V
    .locals 5
    sget-object v0, {WAITER}->scanned:Ljava/util/Set;
    invoke-interface {{v0}}, Ljava/util/Set;->size()I
    move-result v1
    const/16 v2, 0x80
    if-lt v1, v2, :room
    invoke-interface {{v0}}, Ljava/util/Set;->clear()V
    :room
    if-eqz p0, :no_path
    invoke-interface {{v0, p0}}, Ljava/util/Set;->add(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :no_path
    sget-object v1, {WAITER}->context:Landroid/content/Context;
    if-eqz v1, :no_path
    new-instance v1, {TOUCH}
    invoke-direct {{v1, p0}}, {TOUCH}-><init>(Ljava/lang/String;)V
    new-instance v2, Landroid/os/Handler;
    invoke-static {{}}, Landroid/os/Looper;->getMainLooper()Landroid/os/Looper;
    move-result-object v3
    invoke-direct {{v2, v3}}, Landroid/os/Handler;-><init>(Landroid/os/Looper;)V
    const-wide/16 v3, 0x1f4
    invoke-virtual {{v2, v1, v3, v4}}, Landroid/os/Handler;->postDelayed(Ljava/lang/Runnable;J)Z
    :no_path
    if-eqz p1, :no_uri
    invoke-virtual {{p1}}, Landroid/net/Uri;->getLastPathSegment()Ljava/lang/String;
    move-result-object v1
    if-eqz v1, :no_uri
    invoke-interface {{v0, v1}}, Ljava/util/Set;->add(Ljava/lang/Object;)Z
    :no_uri
    new-instance v0, Ljava/lang/StringBuilder;
    const-string v1, "Media scanned: "
    invoke-direct {{v0, v1}}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V
    invoke-virtual {{v0, p1}}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;
    invoke-virtual {{v0}}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v0
    const-string v1, {TAG}
    invoke-static {{v1, v0}}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    return-void
.end method

.method private static isFinal({THUMB})Z
    .locals 2
    iget-boolean v0, p0, {THUMB}->{SAVED}:Z
    if-nez v0, :yes
    iget-object v0, p0, {THUMB}->{URI}:Landroid/net/Uri;
    if-eqz v0, :yes
    invoke-virtual {{v0}}, Landroid/net/Uri;->getLastPathSegment()Ljava/lang/String;
    move-result-object v0
    if-eqz v0, :yes
    sget-object v1, {WAITER}->scanned:Ljava/util/Set;
    invoke-interface {{v1, v0}}, Ljava/util/Set;->contains(Ljava/lang/Object;)Z
    move-result v0
    return v0
    :yes
    const/4 v0, 0x1
    return v0
.end method

.method static defer({ACTIVITY}{HELPER}{CALLBACK}{THUMB}Z)Z
    .locals 6
    sget-boolean v0, {WAITER}->opening:Z
    if-nez v0, :ready
    if-eqz p3, :ready
    iget-object v0, p3, {THUMB}->{MIME}:Ljava/lang/String;
    if-eqz v0, :ready
    const-string v1, "image/"
    invoke-virtual {{v0, v1}}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
    move-result v0
    if-eqz v0, :ready
    invoke-static {{p3}}, {WAITER}->isFinal({THUMB})Z
    move-result v0
    if-nez v0, :ready
    # Only photos taken in the last 30 seconds can still be processing.
    invoke-static {{}}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iget-wide v2, p3, {THUMB}->{DATE}:J
    sub-long/2addr v0, v2
    const-wide/16 v2, 0x7530
    cmp-long v2, v0, v2
    if-gtz v2, :ready
    const-wide/16 v2, -0x7530
    cmp-long v2, v0, v2
    if-ltz v2, :ready
    iget-object v2, p1, {HELPER}->pendingFinalPhoto:{WAITER}
    if-eqz v2, :queue
    iget-object v3, v2, {WAITER}->thumbnail:{THUMB}
    if-ne v3, p3, :queue
    iput-object p2, v2, {WAITER}->callback:{CALLBACK}
    iput-boolean p4, v2, {WAITER}->allowed:Z
    goto :deferred
    :queue
    new-instance v2, {WAITER}
    invoke-direct {{v2}}, {WAITER}-><init>()V
    iput-object p0, v2, {WAITER}->activity:{ACTIVITY}
    iput-object p1, v2, {WAITER}->gallery:{HELPER}
    iput-object p2, v2, {WAITER}->callback:{CALLBACK}
    iput-object p3, v2, {WAITER}->thumbnail:{THUMB}
    iput-boolean p4, v2, {WAITER}->allowed:Z
    iput-object v2, p1, {HELPER}->pendingFinalPhoto:{WAITER}
    new-instance v3, Ljava/lang/StringBuilder;
    const-string v4, "Waiting for final photo: "
    invoke-direct {{v3, v4}}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V
    iget-object v4, p3, {THUMB}->{URI}:Landroid/net/Uri;
    invoke-virtual {{v3, v4}}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;
    const-string v4, ", age ms: "
    invoke-virtual {{v3, v4}}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {{v3, v0, v1}}, Ljava/lang/StringBuilder;->append(J)Ljava/lang/StringBuilder;
    invoke-virtual {{v3}}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v3
    const-string v4, {TAG}
    invoke-static {{v4, v3}}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    invoke-direct {{v2}}, {WAITER}->schedule()V
    :deferred
    const/4 v0, 0x1
    return v0
    :ready
    const/4 v0, 0x0
    return v0
.end method

.method private schedule()V
    .locals 3
    new-instance v0, Landroid/os/Handler;
    invoke-static {{}}, Landroid/os/Looper;->getMainLooper()Landroid/os/Looper;
    move-result-object v1
    invoke-direct {{v0, v1}}, Landroid/os/Handler;-><init>(Landroid/os/Looper;)V
    const-wide/16 v1, 0x64
    invoke-virtual {{v0, p0, v1, v2}}, Landroid/os/Handler;->postDelayed(Ljava/lang/Runnable;J)Z
    return-void
.end method

.method public run()V
    .locals 5
    iget-object v0, p0, {WAITER}->gallery:{HELPER}
    iget-object v1, v0, {HELPER}->pendingFinalPhoto:{WAITER}
    if-ne v1, p0, :done
    iget-object v1, p0, {WAITER}->activity:{ACTIVITY}
    invoke-virtual {{v1}}, Landroid/app/Activity;->isFinishing()Z
    move-result v2
    if-nez v2, :cancel
    invoke-virtual {{v1}}, Landroid/app/Activity;->hasWindowFocus()Z
    move-result v2
    if-eqz v2, :cancel
    iget-object v1, p0, {WAITER}->thumbnail:{THUMB}
    invoke-static {{v1}}, {WAITER}->isFinal({THUMB})Z
    move-result v2
    const-string v3, "Final photo ready; opening gallery"
    if-nez v2, :open
    iget v2, p0, {WAITER}->attempts:I
    add-int/lit8 v2, v2, 0x1
    iput v2, p0, {WAITER}->attempts:I
    const-string v3, "Final photo wait timed out; opening gallery"
    const/16 v4, 0x64
    if-lt v2, v4, :again
    goto :open
    :again
    invoke-direct {{p0}}, {WAITER}->schedule()V
    return-void
    :open
    const/4 v2, 0x0
    iput-object v2, v0, {HELPER}->pendingFinalPhoto:{WAITER}
    const-string v2, {TAG}
    invoke-static {{v2, v3}}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    const/4 v2, 0x1
    sput-boolean v2, {WAITER}->opening:Z
    :try_start
    iget-object v2, p0, {WAITER}->callback:{CALLBACK}
    iget-boolean v3, p0, {WAITER}->allowed:Z
    invoke-virtual {{v0, v2, v1, v3}}, {HELPER}->{METHOD}{SIGNATURE}
    :try_end
    .catchall {{:try_start .. :try_end}} :restore
    const/4 v2, 0x0
    sput-boolean v2, {WAITER}->opening:Z
    return-void
    :restore
    move-exception v2
    const/4 v3, 0x0
    sput-boolean v3, {WAITER}->opening:Z
    throw v2
    :cancel
    const-string v1, {TAG}
    const-string v2, "Camera left before final photo; not opening gallery"
    invoke-static {{v1, v2}}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    const/4 v1, 0x0
    iput-object v1, v0, {HELPER}->pendingFinalPhoto:{WAITER}
    :done
    return-void
.end method
'''

    scan = f'''.class final {SCAN}
.super Ljava/lang/Object;
.implements {LISTENER}

.field private final inner:{LISTENER}

.method constructor <init>({LISTENER})V
    .locals 0
    invoke-direct {{p0}}, Ljava/lang/Object;-><init>()V
    iput-object p1, p0, {SCAN}->inner:{LISTENER}
    return-void
.end method

.method public onScanCompleted(Ljava/lang/String;Landroid/net/Uri;)V
    .locals 1
    invoke-static {{p1, p2}}, {WAITER}->markScanned(Ljava/lang/String;Landroid/net/Uri;)V
    iget-object v0, p0, {SCAN}->inner:{LISTENER}
    if-eqz v0, :done
    invoke-interface {{v0, p1, p2}}, {LISTENER}->onScanCompleted(Ljava/lang/String;Landroid/net/Uri;)V
    :done
    return-void
.end method
'''
    (folder / "FinalPhotoPreview.smali").write_text(waiter, encoding='utf-8')
    touch = f'''.class final {TOUCH}
.super Ljava/lang/Object;
.implements Ljava/lang/Runnable;

.field private final path:Ljava/lang/String;

.method constructor <init>(Ljava/lang/String;)V
    .locals 0
    invoke-direct {{p0}}, Ljava/lang/Object;-><init>()V
    iput-object p1, p0, {TOUCH}->path:Ljava/lang/String;
    return-void
.end method

.method public run()V
    .locals 6
    iget-object v0, p0, {TOUCH}->path:Ljava/lang/String;
    new-instance v1, Ljava/io/File;
    invoke-direct {{v1, v0}}, Ljava/io/File;-><init>(Ljava/lang/String;)V
    invoke-virtual {{v1}}, Ljava/io/File;->lastModified()J
    move-result-wide v2
    const-wide/16 v4, 0x0
    cmp-long v4, v2, v4
    if-gtz v4, :bump
    return-void
    :bump
    const-wide/16 v4, 0x3e8
    add-long/2addr v2, v4
    invoke-virtual {{v1, v2, v3}}, Ljava/io/File;->setLastModified(J)Z
    move-result v1
    if-nez v1, :scan
    return-void
    :scan
    const-string v1, {TAG}
    const-string v2, "Moved mtime one second later; rescanning"
    invoke-static {{v1, v2}}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    sget-object v1, {WAITER}->context:Landroid/content/Context;
    filled-new-array {{v0}}, [Ljava/lang/String;
    move-result-object v0
    new-instance v2, {SCAN}
    const/4 v3, 0x0
    invoke-direct {{v2, v3}}, {SCAN}-><init>({LISTENER})V
    invoke-static {{v1, v0, v3, v2}}, {REAL_SCAN}
    return-void
.end method
'''
    (folder / "FinalPhotoPreview$Scan.smali").write_text(scan, encoding='utf-8')
    (folder / "FinalPhotoPreview$Touch.smali").write_text(touch, encoding='utf-8')

def blob_fixup_strip_oem_permissions(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Strip undefined OEM permission gates from component declarations while
    # keeping the components registered.
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    if not manifest.exists():
        return

    data = manifest.read_text(encoding='utf-8')
    fixed = re.sub(
        r'\s+android:permission="(?:oplus|oppo|com\.oplus|com\.oppo|com\.heytap)[^"]*"',
        '',
        data,
    )
    if fixed != data:
        manifest.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_oppo_component_safe(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    data = manifest.read_text(encoding='utf-8') if manifest.exists() else ''
    permission = '    <uses-permission android:name="oppo.permission.OPPO_COMPONENT_SAFE"/>\n'
    if 'oppo.permission.OPPO_COMPONENT_SAFE' not in data:
        data = data.replace(
            '    <uses-permission android:name="oplus.permission.OPLUS_COMPONENT_SAFE"/>\n',
            '    <uses-permission android:name="oplus.permission.OPLUS_COMPONENT_SAFE"/>\n'
            + permission,
            1,
        )
        manifest.write_text(data, encoding='utf-8')

def blob_fixup_opluscamera_uses_library(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    data = manifest.read_text(encoding='utf-8') if manifest.exists() else ''
    if not data or 'oplus.camera.stubs' in data:
        return

    entry = '        <uses-library android:name="oplus.camera.stubs" android:required="false"/>\n'
    sdk_entry = '        <uses-library android:name="com.oplus.camera.unit.sdk" android:required="false"/>\n'
    if sdk_entry in data:
        data = data.replace(sdk_entry, entry + sdk_entry, 1)
        manifest.write_text(data, encoding='utf-8')
    elif '</application>' in data:
        data = data.replace('</application>', entry + '    </application>', 1)
        manifest.write_text(data, encoding='utf-8')

def blob_fixup_oplus_camera_system_properties(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8')
        fixed = data
        for old, new in {
            'Lcom/oplus/wrapper/os/SystemProperties;': 'Landroid/os/SystemProperties;',
            'Lcom/oplus/wrapper/os/UserHandle;': 'Landroid/os/UserHandle;',
            'Lcom/oplus/wrapper/os/Trace;': 'Landroid/os/Trace;',
            'Lcom/oplus/wrapper/os/Debug;': 'Landroid/os/Debug;',
        }.items():
            fixed = fixed.replace(old, new)
        if fixed != data:
            smali.write_text(fixed, encoding='utf-8')

def blob_fixup_oplus_camera_framework_shims(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8')
        fixed = data
        for old_tag, new_tag in {
            'com.oplus.capture.flash.need': 'com.oplus.flashtrigger.state',
            'com.oplus.flash.status': 'com.oplus.flashtrigger.state',
            'com.oplus.outflash.flashtype': 'com.oplus.flashtrigger.state',
            'com.oplus.preview.outflash.connected': 'com.oplus.flashtrigger.state',
            'com.oplus.flash.IntensityControl': 'com.oplus.flashtrigger.state',
            'com.oplus.facebeauty.custom': 'com.oplus.facebeauty.level',
            'com.oplus.aec.customAE.enable': 'com.oplus.macro.closeup.enable',
            'com.oplus.DolIsStaggerState': 'com.oplus.capture.request.idx',
            'com.oplus.iris.aperture.switching': 'com.oplus.capture.request.idx',
            'com.oplus.isRawMax': 'com.oplus.capture.request.idx',
            'com.oplus.is.master.mode': 'com.oplus.capture.request.idx',
            'com.oplus.control.face.dr': 'com.oplus.capture.request.idx',
            'com.oplus.fallback.stable': 'com.oplus.capture.request.idx',
            'com.oplus.capture.job.type': 'com.oplus.capture.request.idx',
            'com.oplus.capture.request.need.preview.stream': 'com.oplus.capture.request.idx',
            'com.oplus.filter.mode': 'com.oplus.capture.request.idx',
            'com.oplus.app.filter.type': 'com.oplus.capture.request.idx',
            'com.oplus.aicolor.rear.enable': 'com.oplus.capture.request.idx',
            'com.oplus.camera.3d.api.state': 'com.oplus.capture.request.idx',
            'com.oplus.camera.configure.thermal.level': 'com.oplus.capture.request.idx',
            'com.oplus.camera.pi.enable': 'com.oplus.capture.request.idx',
            'com.oplus.camera.pi.enable_list': 'com.oplus.capture.request.idx',
            'com.oplus.asd.hdr.scope': 'com.oplus.capture.request.idx',
            'com.oplus.night.se.enable': 'com.oplus.capture.request.idx',
            'com.oplus.preview.ai.preset.asd.enable': 'com.oplus.capture.request.idx',
            'com.oplus.lsd.enable': 'com.oplus.capture.request.idx',
            'com.oplus.only.zoom.change': 'com.oplus.capture.request.idx',
            'com.oplus.config.aeExposureCompensation': 'com.oplus.capture.request.idx',
            'com.oplus.naturetone.state': 'com.oplus.capture.request.idx',
            'com.oplus.hal.fluency': 'com.oplus.capture.request.idx',
            'com.oplus.double.ois.wirecutoff.detection.sn': 'com.oplus.capture.request.idx',
            'com.oplus.process.pid': 'com.oplus.capture.request.idx',
            'com.oplus.TR.processing.state': 'com.oplus.capture.request.idx',
            'com.oplus.capture.request.idx_list': 'com.oplus.capture.request.idx',
            'com.oplus.capture.request.picture.size.scale': 'com.oplus.capture.request.idx',
            'com.oplus.picture.offset.time': 'com.oplus.capture.request.idx',
            'com.oplus.izoom.ability.support': 'com.oplus.aps.zoom.feature',
            'com.oplus.mipiraw.online.bpc': 'com.oplus.capture.mipiraw.online.bpc',
            'com.oplus.full.bining.qbc.enable': 'com.oplus.camera.is.from.main.menu',
            'com.oplus.rear.remosaic.enable': 'com.oplus.camera.is.from.main.menu',
            'com.oplus.burst.capture.single': 'com.oplus.camera.is.from.main.menu',
            'com.oplus.defer.force.start': 'com.oplus.camera.is.from.main.menu',
            'com.oplus.flash.snapshot.use.nonzsl': 'com.oplus.camera.is.from.main.menu',
            'com.oplus.algo.visualization.enable': 'com.oplus.multiobj.info.visualization',
            'com.oplus.camera.algo.visualization.enable': 'com.oplus.multiobj.info.visualization',
            'com.oplus.sod.enable': 'com.oplus.sod.touch.region',
            'com.oplus.caller.package.name': 'com.oplus.packageName',
            'com.oplus.device.orientation': 'com.oplus.preview.orientation',
        }.items():
            fixed = fixed.replace(old_tag, new_tag)
        fixed = re.sub(
            r'(?m)^\.implements Ljava/lang/Object;\n',
            '',
            fixed,
        )
        fixed = re.sub(
            r'(?m)^(\s*)invoke-virtual \{([vp]\d+)\}, Ljava/lang/Enum;->name\(\)Ljava/lang/String;',
            r'\1invoke-static {\2}, Ljava/lang/String;->valueOf(Ljava/lang/Object;)Ljava/lang/String;',
            fixed,
        )
        if smali.match('*/com/oplus/camera/CameraManager$a.smali'):
            fixed = fixed.replace(
                '    invoke-virtual {p0}, Landroid/os/AsyncTask;->isCancelled()Z\n'
                '\n'
                '    .line 29\n'
                '    .line 30\n'
                '    .line 31\n'
                '    move-result p1\n'
                '\n'
                '    .line 32\n'
                '    if-nez p1, :cond_4\n'
                '\n'
                '    .line 33\n'
                '    .line 34\n'
                '    sget p1, Lqk/p;->p:I\n',
                '    invoke-virtual {p0}, Landroid/os/AsyncTask;->isCancelled()Z\n'
                '\n'
                '    .line 29\n'
                '    .line 30\n'
                '    .line 31\n'
                '    move-result p1\n'
                '\n'
                '    .line 32\n'
                '    if-nez p1, :cond_4\n'
                '\n'
                '    .line 33\n'
                '    .line 34\n'
                '    const/4 p1, 0x0\n',
                1,
            )

        if smali.match('*/in/x0.smali'):
            fixed = _noop_smali_method(fixed, 'public final S6()V')

        if smali.name == 'Performance.smali':
            fixed = _noop_smali_method(fixed, 'public static setIOPriority(I)V')
            fixed = _noop_smali_method(fixed, 'private static synthetic lambda$registerOsenseEventCallback$44()V')
            fixed = _noop_smali_method(fixed, 'private static registerOsenseEventCallback()V')
            fixed = _noop_smali_method(fixed, 'private static unregisterOsenseEventCallback()V')
            fixed = _noop_smali_method(fixed, 'public static requestLongTimeTaskMode()V')
            fixed = _noop_smali_method(fixed, 'public static cancelLongTimeTaskMode()V')

        if False and smali.match('*/com/oplus/ocs/camera/CameraUnitImpl$4.smali'):
            fixed = _noop_smali_method(fixed, 'public run()V')

        if False and smali.match('*/com/oplus/ocs/camera/CameraUnitImpl.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public isAuthedClient(Landroid/content/Context;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x1\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/com/oplus/aiunit/configuration/OSRepository.smali'):
            empty_map_body = _empty_map_smali_body()
            for signature in (
                'private final listFilesFromOS(Ljava/lang/String;Ljava/lang/String;)Ljava/util/Map;',
                'public static synthetic listFilesFromOS$default(Lcom/oplus/aiunit/configuration/OSRepository;Ljava/lang/String;Ljava/lang/String;ILjava/lang/Object;)Ljava/util/Map;',
                'private final listFilesFromOsV2(Ljava/lang/String;)Ljava/util/Map;',
                'public final listPreinstalledOap2(Landroid/content/Context;)Ljava/util/Map;',
                'public final listPreinstalledOapOaa2(Landroid/content/Context;)Ljava/util/Map;',
                'private final readFilesFromOS(Ljava/lang/String;)Ljava/util/Map;',
                'private final readFilesFromOsV2(Ljava/lang/String;)Ljava/util/Map;',
                'public final readPreInstalledOrangeResConfig()Ljava/util/Map;',
                'public final readPreInstalledUnitConfig()Ljava/util/Map;',
                'public final readPreInstalledUnitConfigV2()Ljava/util/Map;',
            ):
                fixed = _replace_smali_method(fixed, signature, empty_map_body)

        if smali.match('*/com/oplus/ocs/camera/producer/info/CameraCharacteristicsHelper.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static getCameraIdType(Ljava/lang/String;)Lcom/oplus/ocs/camera/producer/info/CameraIdType;',
                '    .locals 4\n'
                '\n'
                '    sget-object v0, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsHelper;->sCameraIdTypeMap:Ljava/util/Map;\n'
                '\n'
                '    invoke-interface {v0, p0}, Ljava/util/Map;->get(Ljava/lang/Object;)Ljava/lang/Object;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    check-cast v1, Lcom/oplus/ocs/camera/producer/info/CameraIdType;\n'
                '\n'
                '    if-eqz v1, :cond_0\n'
                '\n'
                '    return-object v1\n'
                '\n'
                '    :cond_0\n'
                '    const/4 v2, -0x1\n'
                '\n'
                '    const-string v3, "rear_main"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_1\n'
                '\n'
                '    const/4 v2, 0x0\n'
                '\n'
                '    goto :goto_0\n'
                '\n'
                '    :cond_1\n'
                '    const-string v3, "front_main"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_2\n'
                '\n'
                '    const/4 v2, 0x1\n'
                '\n'
                '    goto :goto_0\n'
                '\n'
                '    :cond_2\n'
                '    const-string v3, "rear_wide"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_3\n'
                '\n'
                '    const/4 v2, 0x2\n'
                '\n'
                '    goto :goto_0\n'
                '\n'
                '    :cond_3\n'
                '    const-string v3, "rear_tele"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_4\n'
                '\n'
                '    const/4 v2, 0x3\n'
                '\n'
                '    goto :goto_0\n'
                '\n'
                '    :cond_4\n'
                '    const-string v3, "rear_ultra_tele"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_5\n'
                '\n'
                '    const/4 v2, 0x4\n'
                '\n'
                '    goto :goto_0\n'
                '\n'
                '    :cond_5\n'
                '    const-string v3, "rear_main_front_main"\n'
                '\n'
                '    invoke-virtual {v3, p0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    if-eqz v3, :cond_6\n'
                '\n'
                '    const/16 v2, 0x64\n'
                '\n'
                '    :cond_6\n'
                '    :goto_0\n'
                '    if-ltz v2, :cond_7\n'
                '\n'
                '    new-instance v1, Lcom/oplus/ocs/camera/producer/info/CameraIdType;\n'
                '\n'
                '    invoke-direct {v1, p0, v2}, Lcom/oplus/ocs/camera/producer/info/CameraIdType;-><init>(Ljava/lang/String;I)V\n'
                '\n'
                '    invoke-interface {v0, p0, v1}, Ljava/util/Map;->put(Ljava/lang/Object;Ljava/lang/Object;)Ljava/lang/Object;\n'
                '\n'
                '    sget-object p0, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsHelper;->sCameraIdArray:Landroid/util/SparseArray;\n'
                '\n'
                '    invoke-virtual {p0, v2, v1}, Landroid/util/SparseArray;->put(ILjava/lang/Object;)V\n'
                '\n'
                '    return-object v1\n'
                '\n'
                '    :cond_7\n'
                '    const/4 p0, 0x0\n'
                '\n'
                '    return-object p0\n',
            )
            fixed = fixed.replace(
                '    .line 123\n'
                '    :goto_3\n'
                '    sget-object v12, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper;->KEY_AVAILABLE_STREAM_FPS_RANGES:Landroid/hardware/camera2/CameraCharacteristics$Key;\n',
                '    .line 123\n'
                '    :goto_3\n'
                '    const-string v13, "0"\n'
                '\n'
                '    invoke-virtual {v13, v7}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    if-eqz v13, :cond_op15_camera_type_1\n'
                '\n'
                '    const/4 v10, 0x0\n'
                '\n'
                '    goto :cond_op15_camera_type_done\n'
                '\n'
                '    :cond_op15_camera_type_1\n'
                '    const-string v13, "1"\n'
                '\n'
                '    invoke-virtual {v13, v7}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    if-eqz v13, :cond_op15_camera_type_2\n'
                '\n'
                '    const/4 v10, 0x1\n'
                '\n'
                '    goto :cond_op15_camera_type_done\n'
                '\n'
                '    :cond_op15_camera_type_2\n'
                '    const-string v13, "2"\n'
                '\n'
                '    invoke-virtual {v13, v7}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    if-eqz v13, :cond_op15_camera_type_3\n'
                '\n'
                '    const/4 v10, 0x2\n'
                '\n'
                '    goto :cond_op15_camera_type_done\n'
                '\n'
                '    :cond_op15_camera_type_3\n'
                '    const-string v13, "3"\n'
                '\n'
                '    invoke-virtual {v13, v7}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    if-eqz v13, :cond_op15_camera_type_4\n'
                '\n'
                '    const/4 v10, 0x6\n'
                '\n'
                '    goto :cond_op15_camera_type_done\n'
                '\n'
                '    :cond_op15_camera_type_4\n'
                '    const-string v13, "4"\n'
                '\n'
                '    invoke-virtual {v13, v7}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    if-eqz v13, :cond_op15_camera_type_done\n'
                '\n'
                '    const/16 v10, 0x1a\n'
                '\n'
                '    :cond_op15_camera_type_done\n'
                '    sget-object v12, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper;->KEY_AVAILABLE_STREAM_FPS_RANGES:Landroid/hardware/camera2/CameraCharacteristics$Key;\n',
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl.smali'):
            fixed = fixed.replace(
                '.method public openCameraDevice(ILandroid/os/Handler;)V\n'
                '    .locals 6\n',
                '.method public openCameraDevice(ILandroid/os/Handler;)V\n'
                '    .locals 8\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {v1, p1, v3, p2}, Landroid/hardware/camera2/CameraManager;->openCamera(Ljava/lang/String;Landroid/hardware/camera2/CameraDevice$StateCallback;Landroid/os/Handler;)V\n'
                '\n'
                '    .line 2919\n',
                '    const-string v6, "OP15Unit"\n'
                '\n'
                '    new-instance v7, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v4, "Camera2Impl openCameraDevice requested id="\n'
                '\n'
                '    invoke-direct {v7, v4}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v7, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v7}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v7\n'
                '\n'
                '    invoke-static {v6, v7}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v6\n'
                '\n'
                '    invoke-virtual {v1, p1, v3, p2}, Landroid/hardware/camera2/CameraManager;->openCamera(Ljava/lang/String;Landroid/hardware/camera2/CameraDevice$StateCallback;Landroid/os/Handler;)V\n'
                '\n'
                '    .line 2919\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mDeviceVariable:Landroid/os/ConditionVariable;\n'
                '\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    return-void\n',
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mDeviceVariable:Landroid/os/ConditionVariable;\n'
                '\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string p0, "OP15Unit"\n'
                '\n'
                '    const-string p1, "Camera2Impl openCameraDevice block returned"\n'
                '\n'
                '    invoke-static {p0, p1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    return-void\n',
                1,
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl$2.smali'):
            fixed = fixed.replace(
                '.method public onOpened(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 2\n',
                '.method public onOpened(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 3\n'
                '\n'
                '    const-string v0, "OP15Unit"\n'
                '\n'
                '    new-instance v1, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, "Camera2Impl.StateCallback onOpened device="\n'
                '\n'
                '    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v1, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2StateMachineImpl$1.smali'):
            fixed = fixed.replace(
                '.method public onOpened(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 1\n',
                '.method public onOpened(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 2\n'
                '\n'
                '    const-string v0, "OP15Unit"\n'
                '\n'
                '    const-string v1, "StateMachine inner onOpened entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2StateMachineImpl$StateMachineHandler.smali'):
            fixed = fixed.replace(
                '    invoke-interface {p1, v0, v1}, Lcom/oplus/ocs/camera/producer/device/Camera2Interface;->openCameraDevice(ILandroid/os/Handler;)V\n'
                '\n'
                '    .line 375\n',
                '    invoke-interface {p1, v0, v1}, Lcom/oplus/ocs/camera/producer/device/Camera2Interface;->openCameraDevice(ILandroid/os/Handler;)V\n'
                '\n'
                '    const-string p1, "OP15Unit"\n'
                '\n'
                '    const-string v0, "StateMachine MSG_OPEN_CAMERA_DEVICE returned from openCameraDevice"\n'
                '\n'
                '    invoke-static {p1, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    .line 375\n',
                1,
            )

        if smali.match('*/vj/k.smali'):
            fixed = fixed.replace(
                '    iget-object p0, p0, Lvj/k;->K:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 648\n'
                '    .line 649\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 650\n',
                '    iget-object p0, p0, Lvj/k;->K:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string v9, "OP15Preview"\n'
                '\n'
                '    new-instance v10, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v0, "J waiting K="\n'
                '\n'
                '    invoke-direct {v10, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-static {p0}, Ljava/lang/System;->identityHashCode(Ljava/lang/Object;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    invoke-virtual {v10, v0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v10}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v10\n'
                '\n'
                '    invoke-static {v9, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v9\n'
                '\n'
                '    .line 648\n'
                '    .line 649\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string v9, "OP15Preview"\n'
                '\n'
                '    const-string v10, "J released K"\n'
                '\n'
                '    invoke-static {v9, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v9\n'
                '\n'
                '    .line 650\n',
                1,
            )

        if smali.match('*/com/oplus/camera/Camera$h.smali'):
            fixed = fixed.replace(
                '.method public final onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V\n'
                '    .locals 3\n',
                '.method public final onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V\n'
                '    .locals 3\n'
                '\n'
                '    const-string v0, "OP15ApsBind"\n'
                '\n'
                '    const-string v1, "Camera$h onServiceConnected entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p1, p0, Lcom/oplus/camera/CameraManager;->J:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 106\n'
                '    .line 107\n'
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 108\n',
                '    iget-object p1, p0, Lcom/oplus/camera/CameraManager;->J:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string p2, "OP15ApsBind"\n'
                '\n'
                '    const-string v0, "Camera$h waiting CameraManager.J"\n'
                '\n'
                '    invoke-static {p2, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p2\n'
                '\n'
                '    .line 106\n'
                '    .line 107\n'
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string p1, "OP15ApsBind"\n'
                '\n'
                '    const-string p2, "Camera$h CameraManager.J released"\n'
                '\n'
                '    invoke-static {p1, p2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    .line 108\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p1, p1, Lvj/k;->K:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 120\n'
                '    .line 121\n'
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    .line 122\n',
                '    iget-object p1, p1, Lvj/k;->K:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string v0, "OP15Preview"\n'
                '\n'
                '    new-instance p2, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v1, "Camera$h opening K="\n'
                '\n'
                '    invoke-direct {p2, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-static {p1}, Ljava/lang/System;->identityHashCode(Ljava/lang/Object;)I\n'
                '\n'
                '    move-result v1\n'
                '\n'
                '    invoke-virtual {p2, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {p2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object p2\n'
                '\n'
                '    invoke-static {v0, p2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    .line 120\n'
                '    .line 121\n'
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    .line 122\n',
                1,
            )

        if smali.match('*/com/oplus/camera/Camera$i.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 4\n',
                '.method public final run()V\n'
                '    .locals 4\n'
                '\n'
                '    const-string v0, "OP15ApsBind"\n'
                '\n'
                '    const-string v1, "Camera$i bind runnable entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )
            fixed = fixed.replace(
                '    sget-object v2, Lcom/oplus/camera/MyApplication;->d:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 51\n'
                '    .line 52\n'
                '    invoke-virtual {v2}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 53\n',
                '    const-string v2, "OP15ApsBind"\n'
                '\n'
                '    const-string v3, "Camera$i skip MyApplication.d wait before APS bind"\n'
                '\n'
                '    invoke-static {v2, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v2\n'
                '\n'
                '    .line 53\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p0, v0, v1, v2, v3}, Landroid/content/Context;->bindService(Landroid/content/Intent;ILjava/util/concurrent/Executor;Landroid/content/ServiceConnection;)Z\n'
                '\n'
                '    .line 75\n',
                '    invoke-virtual {p0, v0, v1, v2, v3}, Landroid/content/Context;->bindService(Landroid/content/Intent;ILjava/util/concurrent/Executor;Landroid/content/ServiceConnection;)Z\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    const-string v1, "OP15ApsBind"\n'
                '\n'
                '    new-instance v2, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, "Camera$i bindService result="\n'
                '\n'
                '    invoke-direct {v2, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v2, v0}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v0\n'
                '\n'
                '    invoke-static {v1, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    .line 75\n',
                1,
            )

        if False and smali.match('*/mj/r3.smali'):
            fixed = fixed.replace(
                '    invoke-virtual {p0}, Lmj/r3;->x()V\n'
                '\n'
                '    .line 24\n'
                '    .line 25\n'
                '    .line 26\n'
                '    return-void\n',
                '    invoke-virtual {p0}, Lmj/r3;->x()V\n'
                '\n'
                '    iget-object v0, p0, Lmj/r3;->L:Lvj/k;\n'
                '\n'
                '    if-eqz v0, :cond_op15_c0_k_done\n'
                '\n'
                '    iget-object v0, v0, Lvj/k;->K:Landroid/os/ConditionVariable;\n'
                '\n'
                '    if-eqz v0, :cond_op15_c0_k_done\n'
                '\n'
                '    const-string v1, "OP15Preview"\n'
                '\n'
                '    new-instance v2, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string p1, "r3.c0 opening K="\n'
                '\n'
                '    invoke-direct {v2, p1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-static {v0}, Ljava/lang/System;->identityHashCode(Ljava/lang/Object;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    invoke-virtual {v2, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object p1\n'
                '\n'
                '    invoke-static {v1, p1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    invoke-virtual {v0}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    :cond_op15_c0_k_done\n'
                '    .line 24\n'
                '    .line 25\n'
                '    .line 26\n'
                '    return-void\n',
                1,
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl.smali'):
            fixed = fixed.replace(
                '    .line 2976\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mDeviceVariable:Landroid/os/ConditionVariable;\n'
                '\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n',
                '    .line 2976\n'
                '    invoke-direct {p0}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->closeAllImageReader()V\n'
                '\n'
                '    iget-object v1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mCameraStateCallback:Landroid/hardware/camera2/CameraDevice$StateCallback;\n'
                '\n'
                '    if-eqz v1, :cond_op15_direct_closed_callback\n'
                '\n'
                '    iget-object v2, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mCameraDevice:Landroid/hardware/camera2/CameraDevice;\n'
                '\n'
                '    invoke-virtual {v1, v2}, Landroid/hardware/camera2/CameraDevice$StateCallback;->onClosed(Landroid/hardware/camera2/CameraDevice;)V\n'
                '\n'
                '    :cond_op15_direct_closed_callback\n'
                '    iget-object v1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mDeviceVariable:Landroid/os/ConditionVariable;\n'
                '\n'
                '    invoke-virtual {v1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    const/4 v1, 0x0\n'
                '\n'
                '    iput-object v1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->mCameraDevice:Landroid/hardware/camera2/CameraDevice;\n',
            )
            fixed = fixed.replace(
                '    if-nez v1, :cond_0\n'
                '\n'
                '    return-void\n'
                '\n'
                '    .line 2905\n'
                '    :cond_0\n'
                '    invoke-virtual {p0, v1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->updateOplusParams(Landroid/hardware/camera2/CameraManager;)V\n',
                '    if-nez v1, :cond_0\n'
                '\n'
                '    return-void\n'
                '\n'
                '    .line 2905\n'
                '    :cond_0\n'
                '    const/16 v2, 0x64\n'
                '\n'
                '    if-ne p1, v2, :cond_0_op15_real_id\n'
                '\n'
                '    const/4 p1, 0x0\n'
                '\n'
                '    :cond_0_op15_real_id\n'
                '    invoke-virtual {p0, v1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->updateOplusParams(Landroid/hardware/camera2/CameraManager;)V\n',
            )
        if smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl$2.smali'):
            fixed = fixed.replace(
                '.method public onClosed(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 2\n',
                '.method public onClosed(Landroid/hardware/camera2/CameraDevice;)V\n'
                '    .locals 3\n',
            )
            fixed = fixed.replace(
                '    const-string v1, "StateCallback"\n'
                '\n'
                '    invoke-static {v1, v0}, Lcom/oplus/ocs/camera/common/util/CameraUnitLog;->w(Ljava/lang/String;Ljava/lang/String;)V\n'
                '\n'
                '    .line 350\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$2;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n',
                '    const-string v1, "StateCallback"\n'
                '\n'
                '    invoke-static {v1, v0}, Lcom/oplus/ocs/camera/common/util/CameraUnitLog;->w(Ljava/lang/String;Ljava/lang/String;)V\n'
                '\n'
                '    iget-object v2, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$2;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n'
                '\n'
                '    invoke-static {v2}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->-$$Nest$fgetmCameraStateCallback(Lcom/oplus/ocs/camera/producer/device/Camera2Impl;)Landroid/hardware/camera2/CameraDevice$StateCallback;\n'
                '\n'
                '    move-result-object v2\n'
                '\n'
                '    if-eqz v2, :cond_op15_on_closed_forwarded\n'
                '\n'
                '    invoke-virtual {v2, p1}, Landroid/hardware/camera2/CameraDevice$StateCallback;->onClosed(Landroid/hardware/camera2/CameraDevice;)V\n'
                '\n'
                '    :cond_op15_on_closed_forwarded\n'
                '    .line 350\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$2;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n',
            )
        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl$12.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public execute(Ljava/lang/Runnable;)V',
                '    .locals 0\n'
                '\n'
                '    invoke-interface {p1}, Ljava/lang/Runnable;->run()V\n'
                '\n'
                '    return-void\n',
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/Camera2Impl$7.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public onConfigured(Landroid/hardware/camera2/CameraCaptureSession;)V',
                '    .locals 3\n'
                '\n'
                '    .line 838\n'
                '    new-instance v0, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v1, "onConfigured,"\n'
                '\n'
                '    invoke-direct {v0, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v0, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v0\n'
                '\n'
                '    const-string v1, "StateCallback"\n'
                '\n'
                '    invoke-static {v1, v0}, Lcom/oplus/ocs/camera/common/util/CameraUnitLog;->w(Ljava/lang/String;Ljava/lang/String;)V\n'
                '\n'
                '    const-string v0, "CameraUnit.CameraStartupPerformance.onCameraCaptureSessionConfigured"\n'
                '\n'
                '    .line 840\n'
                '    invoke-static {v0}, Lcom/oplus/ocs/camera/common/util/CameraUnitLog;->traceBeginSection(Ljava/lang/String;)V\n'
                '\n'
                '    .line 842\n'
                '    iget-object v1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$7;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n'
                '\n'
                '    invoke-static {v1, p1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->-$$Nest$fputmCaptureSession(Lcom/oplus/ocs/camera/producer/device/Camera2Impl;Landroid/hardware/camera2/CameraCaptureSession;)V\n'
                '\n'
                '    move-object v2, p1\n'
                '\n'
                '    .line 843\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$7;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n'
                '\n'
                '    invoke-static {p1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->-$$Nest$fgetmSessionVariable(Lcom/oplus/ocs/camera/producer/device/Camera2Impl;)Landroid/os/ConditionVariable;\n'
                '\n'
                '    move-result-object p1\n'
                '\n'
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$7;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n'
                '\n'
                '    invoke-static {p1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->-$$Nest$fgetmCameraSessionCallback(Lcom/oplus/ocs/camera/producer/device/Camera2Impl;)Landroid/hardware/camera2/CameraCaptureSession$StateCallback;\n'
                '\n'
                '    move-result-object p1\n'
                '\n'
                '    if-eqz p1, :cond_0_op15_config_forwarded\n'
                '\n'
                '    invoke-virtual {p1, v2}, Landroid/hardware/camera2/CameraCaptureSession$StateCallback;->onConfigured(Landroid/hardware/camera2/CameraCaptureSession;)V\n'
                '\n'
                '    :cond_0_op15_config_forwarded\n'
                '    .line 844\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/producer/device/Camera2Impl$7;->this$0:Lcom/oplus/ocs/camera/producer/device/Camera2Impl;\n'
                '\n'
                '    const/4 p1, 0x0\n'
                '\n'
                '    invoke-static {p0, p1}, Lcom/oplus/ocs/camera/producer/device/Camera2Impl;->-$$Nest$fputmbNotAllowedTakePicture(Lcom/oplus/ocs/camera/producer/device/Camera2Impl;Z)V\n'
                '\n'
                '    .line 846\n'
                '    invoke-static {v0}, Lcom/oplus/ocs/camera/common/util/CameraUnitLog;->traceEndSection(Ljava/lang/String;)V\n'
                '\n'
                '    return-void\n',
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/device/CameraSessionEntity.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public getOperationMode()I',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public setOperationMode(Ljava/lang/String;)V',
                '    .locals 1\n'
                '\n'
                '    const-string v0, "0"\n'
                '\n'
                '    iput-object v0, p0, Lcom/oplus/ocs/camera/producer/device/CameraSessionEntity;->mOperationMode:Ljava/lang/String;\n'
                '\n'
                '    return-void\n',
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter.smali'):
            fixed = fixed.replace(
                '    .line 1508\n'
                '    :goto_1\n'
                '    invoke-static {}, Lcom/oplus/ocs/camera/platform/PlatformUtil;->getPlatformFlag()Ljava/lang/String;\n',
                '    .line 1508\n'
                '    :goto_1\n'
                '    const-string p1, "OP15Retry"\n'
                '\n'
                '    const-string v0, "onCameraOpened retryPendingPreview"\n'
                '\n'
                '    invoke-static {p1, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->this$0:Lcom/oplus/ocs/camera/producer/ProducerImpl;\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mHandler:Landroid/os/Handler;\n'
                '\n'
                '    invoke-virtual {p1, v0}, Lcom/oplus/ocs/camera/producer/ProducerImpl;->retryPendingPreview(Landroid/os/Handler;)V\n'
                '\n'
                '    invoke-static {}, Lcom/oplus/ocs/camera/platform/PlatformUtil;->getPlatformFlag()Ljava/lang/String;\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    .line 1661\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mHandler:Landroid/os/Handler;\n',
                '    invoke-virtual {p1}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->this$0:Lcom/oplus/ocs/camera/producer/ProducerImpl;\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mHandler:Landroid/os/Handler;\n'
                '\n'
                '    invoke-virtual {p1, v0}, Lcom/oplus/ocs/camera/producer/ProducerImpl;->retryPendingPreview(Landroid/os/Handler;)V\n'
                '\n'
                '    .line 1661\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mHandler:Landroid/os/Handler;\n',
            )

        if False and smali.match('*/com/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter.smali'):
            fixed = fixed.replace(
                '    .line 1497\n'
                '    :try_start_3\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mHandler:Landroid/os/Handler;\n'
                '\n'
                '    if-eqz p1, :cond_6\n'
                '\n'
                '    .line 1498\n'
                '    new-instance v0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter$1;\n'
                '\n'
                '    invoke-direct {v0, p0}, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter$1;-><init>(Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;)V\n'
                '\n'
                '    invoke-virtual {p1, v0}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z\n'
                '\n'
                '    goto :goto_1\n'
                '\n'
                '    .line 1505\n'
                '    :cond_6\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mCameraStateCallbackAdapter:Lcom/oplus/ocs/camera/appinterface/CameraStateCallbackAdapter;\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->this$0:Lcom/oplus/ocs/camera/producer/ProducerImpl;\n'
                '\n'
                '    invoke-virtual {p1, v0}, Lcom/oplus/ocs/camera/appinterface/CameraStateCallbackAdapter;->onCameraOpened(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V\n'
                '\n'
                '    .line 1508\n'
                '    :goto_1\n',
                '    .line 1497\n'
                '    :try_start_3\n'
                '    const-string p1, "OP15Unit"\n'
                '\n'
                '    const-string v0, "DefaultAdapter direct onCameraOpened callback"\n'
                '\n'
                '    invoke-static {p1, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    iget-object p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->mCameraStateCallbackAdapter:Lcom/oplus/ocs/camera/appinterface/CameraStateCallbackAdapter;\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl$DefaultCameraStateCallbackAdapter;->this$0:Lcom/oplus/ocs/camera/producer/ProducerImpl;\n'
                '\n'
                '    invoke-virtual {p1, v0}, Lcom/oplus/ocs/camera/appinterface/CameraStateCallbackAdapter;->onCameraOpened(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V\n'
                '\n'
                '    .line 1508\n'
                '    :goto_1\n',
                1,
            )

        if smali.match('*/com/oplus/ocs/camera/producer/ProducerImpl.smali'):
            fixed = fixed.replace(
                '    .line 139\n'
                '    iput-boolean p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mbManageMultiDevice:Z\n',
                '    .line 139\n'
                '    const/4 p1, 0x0\n'
                '\n'
                '    iput-boolean p1, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mbManageMultiDevice:Z\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {v0}, Lcom/oplus/ocs/camera/producer/device/CameraSessionEntity;->getOperationMode()I\n'
                '\n'
                '    move-result p5\n',
                '    invoke-virtual {v0}, Lcom/oplus/ocs/camera/producer/device/CameraSessionEntity;->getOperationMode()I\n'
                '\n'
                '    move-result p5\n'
                '\n'
                '    const/4 p5, 0x0\n',
                1,
            )
            fixed = _replace_smali_method(
                fixed,
                'public setParameter(Landroid/hardware/camera2/CaptureRequest$Key;Ljava/lang/Object;)V',
                '    .locals 1\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mAllStageParameterBuilder:Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    if-nez v0, :cond_0\n'
                '\n'
                '    new-instance v0, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    invoke-direct {v0}, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;-><init>()V\n'
                '\n'
                '    iput-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mAllStageParameterBuilder:Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    :cond_0\n'
                '    invoke-virtual {v0, p1, p2}, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;->set(Landroid/hardware/camera2/CaptureRequest$Key;Ljava/lang/Object;)Lcom/oplus/ocs/camera/metadata/parameter/Parameter$BaseBuilder;\n'
                '\n'
                '    return-void\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public setParameter(Ljava/lang/String;Ljava/lang/Object;)V',
                '    .locals 1\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mAllStageParameterBuilder:Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    if-nez v0, :cond_0\n'
                '\n'
                '    new-instance v0, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    invoke-direct {v0}, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;-><init>()V\n'
                '\n'
                '    iput-object v0, p0, Lcom/oplus/ocs/camera/producer/ProducerImpl;->mAllStageParameterBuilder:Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;\n'
                '\n'
                '    :cond_0\n'
                '    invoke-virtual {v0, p1, p2}, Lcom/oplus/ocs/camera/metadata/parameter/PreviewParameter$Builder;->set(Ljava/lang/String;Ljava/lang/Object;)Lcom/oplus/ocs/camera/metadata/parameter/Parameter$BaseBuilder;\n'
                '\n'
                '    return-void\n',
            )
            # Keep original null-current-mode behavior instead of silently creating
            # a rear photo mode during switch/startPreview.

        if smali.match('*/wl/h.smali'):
            fixed = _noop_smali_method(fixed, 'public final run()V')

        if smali.match('*/nj/d.smali'):
            fixed = fixed.replace(
                '.method public final g7(II)V\n'
                '    .locals 6\n',
                '.method public final g7(II)V\n'
                '    .locals 6\n'
                '\n'
                '    const-string v0, "OP15Switch"\n'
                '\n'
                '    new-instance v1, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, "g7 target="\n'
                '\n'
                '    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v1, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, " openType="\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, " paused="\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    iget-boolean v2, p0, Lnj/d;->d:Z\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, " switching="\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    iget-boolean v2, p0, Lnj/d;->e:Z\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )

        if smali.match('*/uj/g.smali'):
            fixed = fixed.replace(
                '.method public final n(IZ)Z\n'
                '    .locals 6\n',
                '.method public final n(IZ)Z\n'
                '    .locals 8\n'
                '\n'
                '    const-string v0, "OP15Switch"\n'
                '\n'
                '    new-instance v1, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, "DeviceProcessor.n entry arg="\n'
                '\n'
                '    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v1, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, " flag="\n'
                '\n'
                '    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1, p2}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-interface {v2}, Lcom/oplus/camera/b;->a()Z\n'
                '\n'
                '    .line 70\n'
                '    .line 71\n'
                '    .line 72\n'
                '    move-result v0\n'
                '\n'
                '    .line 73\n',
                '    invoke-interface {v2}, Lcom/oplus/camera/b;->a()Z\n'
                '\n'
                '    .line 70\n'
                '    .line 71\n'
                '    .line 72\n'
                '    move-result v0\n'
                '\n'
                '    const-string v6, "OP15Switch"\n'
                '\n'
                '    new-instance v7, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, "DeviceProcessor.n active="\n'
                '\n'
                '    invoke-direct {v7, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v7, v0}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, " openType="\n'
                '\n'
                '    invoke-virtual {v7, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v7, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v7}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v7\n'
                '\n'
                '    invoke-static {v6, v7}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v6\n'
                '\n'
                '    const-string v3, "DeviceProcessor"\n'
                '\n'
                '    .line 73\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-interface {p1}, Ls7/x$h;->Y()J\n'
                '\n'
                '    .line 82\n'
                '    .line 83\n'
                '    .line 84\n'
                '    move-result-wide v4\n'
                '\n'
                '    .line 85\n',
                '    invoke-interface {p1}, Ls7/x$h;->Y()J\n'
                '\n'
                '    .line 82\n'
                '    .line 83\n'
                '    .line 84\n'
                '    move-result-wide v4\n'
                '\n'
                '    const-string v6, "OP15Switch"\n'
                '\n'
                '    new-instance v7, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string p1, "DeviceProcessor.n delay="\n'
                '\n'
                '    invoke-direct {v7, p1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v7, v4, v5}, Ljava/lang/StringBuilder;->append(J)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v7}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v7\n'
                '\n'
                '    invoke-static {v6, v7}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v6\n'
                '\n'
                '    .line 85\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-interface {p1, v4, v5, p0}, Lf6/c;->s2(JLjava/lang/Runnable;)V\n'
                '\n'
                '    .line 106\n',
                '    invoke-interface {p1, v4, v5, p0}, Lf6/c;->s2(JLjava/lang/Runnable;)V\n'
                '\n'
                '    const-string p0, "OP15Switch"\n'
                '\n'
                '    const-string p1, "DeviceProcessor.n scheduled delayed"\n'
                '\n'
                '    invoke-static {p0, p1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 106\n',
                1,
            )
            # Keep the stock app scheduler for immediate opens. Bypassing V5().R0()
            # can open the new camera device while leaving app-side mode/UI state on
            # the old camera, which is exactly what OP15 switch logs showed.
        if smali.match('*/uj/g$c.smali'):
            fixed = fixed.replace(
                '.method public final a()V\n'
                '    .locals 5\n'
                '\n'
                '    .line 1\n'
                '    const-string v0, "DeviceProcessor"\n',
                '.method public final a()V\n'
                '    .locals 5\n'
                '\n'
                '    const-string v0, "OP15Close"\n'
                '\n'
                '    const-string v1, "DeviceProcessor.closeComplete entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    .line 1\n'
                '    const-string v0, "DeviceProcessor"\n',
                1,
            )
            fixed = fixed.replace(
                '    :cond_2\n'
                '    return-void\n',
                '    :cond_2\n'
                '    const-string v0, "OP15Close"\n'
                '\n'
                '    const-string v1, "DeviceProcessor.closeComplete return"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    return-void\n',
                1,
            )
            fixed = fixed.replace(
                '.method public static g(Luj/g$c;ZIZ)V\n'
                '    .locals 12\n',
                '.method public static g(Luj/g$c;ZIZ)V\n'
                '    .locals 12\n'
                '\n'
                '    const-string v10, "OP15Switch"\n'
                '\n'
                '    new-instance v11, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v0, "responseCameraOpened entry first="\n'
                '\n'
                '    invoke-direct {v11, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v11, p1}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v0, " cameraId="\n'
                '\n'
                '    invoke-virtual {v11, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v0, " openedPaused="\n'
                '\n'
                '    invoke-virtual {v11, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11, p3}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v11\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p0}, Lpj/a;->d()I\n'
                '\n'
                '    .line 177\n'
                '    .line 178\n'
                '    .line 179\n'
                '    move-result p0\n'
                '\n'
                '    .line 180\n',
                '    invoke-virtual {p0}, Lpj/a;->d()I\n'
                '\n'
                '    .line 177\n'
                '    .line 178\n'
                '    .line 179\n'
                '    move-result p0\n'
                '\n'
                '    const-string v10, "OP15Switch"\n'
                '\n'
                '    new-instance v11, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v8, "responseCameraOpened taskCount="\n'
                '\n'
                '    invoke-direct {v11, v8}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v11, p0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v8, " cameraId="\n'
                '\n'
                '    invoke-virtual {v11, v8}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v11\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n'
                '\n'
                '    .line 180\n',
                1,
            )
            fixed = fixed.replace(
                '    if-eqz p0, :cond_6\n'
                '\n'
                '    .line 191\n',
                '    const-string v10, "OP15Switch"\n'
                '\n'
                '    new-instance v11, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v8, "responseCameraOpened taskInfoNull="\n'
                '\n'
                '    invoke-direct {v11, v8}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    if-nez p0, :cond_op15_task_not_null\n'
                '\n'
                '    const/4 v8, 0x1\n'
                '\n'
                '    goto :goto_op15_task_null_done\n'
                '\n'
                '    :cond_op15_task_not_null\n'
                '    const/4 v8, 0x0\n'
                '\n'
                '    :goto_op15_task_null_done\n'
                '    invoke-virtual {v11, v8}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v11\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n'
                '\n'
                '    if-eqz p0, :cond_6\n'
                '\n'
                '    .line 191\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p0, v7, Lmj/r3;->L:Lvj/k;\n'
                '\n'
                '    .line 324\n'
                '    .line 325\n'
                '    invoke-virtual {p0, p3}, Lvj/k;->q(Z)V\n',
                '    const-string v10, "OP15Switch"\n'
                '\n'
                '    const-string v11, "responseCameraOpened calling preview q"\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n'
                '\n'
                '    iget-object p0, v7, Lmj/r3;->L:Lvj/k;\n'
                '\n'
                '    .line 324\n'
                '    .line 325\n'
                '    invoke-virtual {p0, p3}, Lvj/k;->q(Z)V\n',
                1,
            )
            fixed = fixed.replace(
                '    :cond_14\n'
                '    const-string p0, "responseCameraOpened, will create session in next task, so drop it!"\n',
                '    :cond_14\n'
                '    const-string v10, "OP15Switch"\n'
                '\n'
                '    const-string v11, "responseCameraOpened dropping for next task"\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n'
                '\n'
                '    const-string p0, "responseCameraOpened, will create session in next task, so drop it!"\n',
                1,
            )
            fixed = fixed.replace(
                '.method public final f(Lcom/oplus/ocs/camera/CameraDevice;I)V\n'
                '    .locals 8\n',
                '.method public final f(Lcom/oplus/ocs/camera/CameraDevice;I)V\n'
                '    .locals 10\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-boolean v0, p0, Luj/g;->w:Z\n'
                '\n'
                '    .line 35\n',
                '    iget-boolean v0, p0, Luj/g;->w:Z\n'
                '\n'
                '    const-string v8, "OP15Switch"\n'
                '\n'
                '    new-instance v9, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, "onCameraOpened entry cameraId="\n'
                '\n'
                '    invoke-direct {v9, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v9, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, " wasPausedOpen="\n'
                '\n'
                '    invoke-virtual {v9, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v9, v0}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, " openType="\n'
                '\n'
                '    invoke-virtual {v9, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    iget v3, p0, Luj/g;->m:I\n'
                '\n'
                '    invoke-virtual {v9, v3}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v9}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v9\n'
                '\n'
                '    invoke-static {v8, v9}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v8\n'
                '\n'
                '    .line 35\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p0}, Lsj/a;->d()Z\n'
                '\n'
                '    .line 82\n'
                '    .line 83\n'
                '    .line 84\n'
                '    move-result v3\n'
                '\n'
                '    .line 85\n',
                '    invoke-virtual {p0}, Lsj/a;->d()Z\n'
                '\n'
                '    .line 82\n'
                '    .line 83\n'
                '    .line 84\n'
                '    move-result v3\n'
                '\n'
                '    new-instance v9, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v8, "onCameraOpened state isPaused="\n'
                '\n'
                '    invoke-direct {v9, v8}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v9, v3}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v8, " appBlocked="\n'
                '\n'
                '    invoke-virtual {v9, v8}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v9, p1}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v9}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v9\n'
                '\n'
                '    const-string v8, "OP15Switch"\n'
                '\n'
                '    invoke-static {v8, v9}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v8\n'
                '\n'
                '    .line 85\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-static {p0, v4, p2, v0}, Luj/g$c;->g(Luj/g$c;ZIZ)V\n'
                '\n'
                '    .line 564\n',
                '    const-string p1, "OP15Switch"\n'
                '\n'
                '    const-string v1, "onCameraOpened call response first=false"\n'
                '\n'
                '    invoke-static {p1, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    invoke-static {p0, v4, p2, v0}, Luj/g$c;->g(Luj/g$c;ZIZ)V\n'
                '\n'
                '    .line 564\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-static {p0, v2, p2, v0}, Luj/g$c;->g(Luj/g$c;ZIZ)V\n'
                '\n'
                '    .line 570\n',
                '    const-string p1, "OP15Switch"\n'
                '\n'
                '    const-string v1, "onCameraOpened call response first=true"\n'
                '\n'
                '    invoke-static {p1, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p1\n'
                '\n'
                '    invoke-static {p0, v2, p2, v0}, Luj/g$c;->g(Luj/g$c;ZIZ)V\n'
                '\n'
                '    .line 570\n',
                1,
            )

        if smali.match('*/s7/b1.smali'):
            fixed = fixed.replace(
                '.method public final A(Z)V\n'
                '    .locals 2\n',
                '.method public final A(Z)V\n'
                '    .locals 4\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p0, v0}, Ls7/b1;->G(Ljava/lang/Runnable;)V\n'
                '\n'
                '    .line 36\n',
                '    const-string v2, "OP15Close"\n'
                '\n'
                '    const-string v3, "b1.A scheduling f0 close runnable"\n'
                '\n'
                '    invoke-static {v2, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v2\n'
                '\n'
                '    invoke-virtual {p0, v0}, Ls7/b1;->G(Ljava/lang/Runnable;)V\n'
                '\n'
                '    const-string v2, "OP15Close"\n'
                '\n'
                '    const-string v3, "b1.A returned from G, waiting n"\n'
                '\n'
                '    invoke-static {v2, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v2\n'
                '\n'
                '    .line 36\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 47\n'
                '    .line 48\n'
                '    .line 49\n'
                '    const-string p0, "closeCameraDevice X"\n',
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string p0, "OP15Close"\n'
                '\n'
                '    const-string v0, "b1.A n released"\n'
                '\n'
                '    invoke-static {p0, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 47\n'
                '    .line 48\n'
                '    .line 49\n'
                '    const-string p0, "closeCameraDevice X"\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {v0, v7}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z\n'
                '\n'
                '    .line 30\n'
                '    .line 31\n'
                '    .line 32\n'
                '    return-void\n'
                '.end method',
                '    invoke-virtual {v0, v7}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    const-string v1, "OP15Preview"\n'
                '\n'
                '    new-instance v2, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, "b1.W post result="\n'
                '\n'
                '    invoke-direct {v2, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v2, v0}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, " operation="\n'
                '\n'
                '    invoke-virtual {v2, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2, p3}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, " mode="\n'
                '\n'
                '    invoke-virtual {v2, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2, p4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v2\n'
                '\n'
                '    invoke-static {v1, v2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v1\n'
                '\n'
                '    .line 30\n'
                '    .line 31\n'
                '    .line 32\n'
                '    return-void\n'
                '.end method',
                1,
            )

        if smali.match('*/s7/f0.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 7\n',
                '.method public final run()V\n'
                '    .locals 7\n'
                '\n'
                '    const-string v3, "OP15Close"\n'
                '\n'
                '    const-string v4, "f0.run entry"\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object v1, v0, Ls7/b1;->q:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 6\n'
                '    .line 7\n'
                '    invoke-virtual {v1}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 8\n',
                '    iget-object v1, v0, Ls7/b1;->q:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string v3, "OP15Close"\n'
                '\n'
                '    const-string v4, "f0 waiting q"\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    .line 6\n'
                '    .line 7\n'
                '    invoke-virtual {v1}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string v3, "OP15Close"\n'
                '\n'
                '    const-string v4, "f0 q released, closing device"\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    .line 8\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-virtual {v0, v3, p0}, Lcom/oplus/ocs/camera/CameraDevice;->close(ZZ)V\n'
                '\n'
                '    .line 52\n',
                '    invoke-virtual {v0, v3, p0}, Lcom/oplus/ocs/camera/CameraDevice;->close(ZZ)V\n'
                '\n'
                '    const-string p0, "OP15Close"\n'
                '\n'
                '    const-string v0, "f0 returned from CameraDevice.close"\n'
                '\n'
                '    invoke-static {p0, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 52\n',
                1,
            )

        if smali.match('*/s7/g0.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 15\n',
                '.method public final run()V\n'
                '    .locals 15\n'
                '\n'
                '    const-string v13, "OP15Preview"\n'
                '\n'
                '    const-string v14, "g0 run entry"\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object v6, v0, Ls7/b1;->o:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 387\n'
                '    .line 388\n'
                '    invoke-virtual {v6}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    .line 389\n',
                '    iget-object v6, v0, Ls7/b1;->o:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string v13, "OP15Preview"\n'
                '\n'
                '    const-string v14, "g0 waiting session configured"\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    .line 387\n'
                '    .line 388\n'
                '    invoke-virtual {v6}, Landroid/os/ConditionVariable;->block()V\n'
                '\n'
                '    const-string v13, "OP15Preview"\n'
                '\n'
                '    const-string v14, "g0 session configured released"\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    .line 389\n',
                1,
            )

        if smali.match('*/uj/b.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 13\n',
                '.method public final run()V\n'
                '    .locals 13\n'
                '\n'
                '    const-string v9, "OP15Switch"\n'
                '\n'
                '    const-string v10, "OpenRunnable.run entry"\n'
                '\n'
                '    invoke-static {v9, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v9\n',
                1,
            )
            fixed = fixed.replace(
                '    new-instance v9, Luj/e;\n'
                '\n'
                '    .line 166\n',
                '    const-string v9, "OP15Switch"\n'
                '\n'
                '    new-instance v10, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v11, "OpenRunnable resolved cameraId="\n'
                '\n'
                '    invoke-direct {v10, v11}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v10, v4}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v11, " openType="\n'
                '\n'
                '    invoke-virtual {v10, v11}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v10, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v10}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v10\n'
                '\n'
                '    invoke-static {v9, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v9\n'
                '\n'
                '    new-instance v9, Luj/e;\n'
                '\n'
                '    .line 166\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-interface {p0, v4, v3}, Ls7/x$c;->s(ILs7/x$d;)V\n'
                '\n'
                '    .line 346\n',
                '    invoke-interface {p0, v4, v3}, Ls7/x$c;->s(ILs7/x$d;)V\n'
                '\n'
                '    const-string p0, "OP15Switch"\n'
                '\n'
                '    const-string v3, "OpenRunnable requested camera open"\n'
                '\n'
                '    invoke-static {p0, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 346\n',
                1,
            )

        if smali.match('*/t5/x0.smali'):
            fixed = _noop_smali_method(fixed, 'public static varargs c([I)V')
            fixed = _noop_smali_method(fixed, 'public static varargs g(Lt5/x0$a;[I)V')

        if smali.match('*/a7/i3.smali'):
            fixed = _noop_smali_method(fixed, 'static constructor <clinit>()V')
            fixed = fixed.replace(
                'Lcom/oplus/shoulderpressure/OplusShoulderPressureManager;',
                'Ljava/lang/Object;',
            )

        if smali.match('*/a7/c3.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static a(Landroid/content/Context;)I',
                '    .locals 1\n'
                '\n'
                '    const/16 v0, 0xff\n'
                '\n'
                '    return v0\n'
            )

        if smali.match('*/a7/e1.smali'):
            fixed = _noop_smali_method(fixed, 'public static e(I)V')

        if smali.match('*/s7/p.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static c(I)Ljava/lang/String;',
                '    .locals 1\n'
                '\n'
                '    packed-switch p0, :pswitch_data_0\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_0\n'
                '    const-string v0, "rear_main"\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_1\n'
                '    const-string v0, "front_main"\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_2\n'
                '    const-string v0, "rear_wide"\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_3\n'
                '    const-string v0, "rear_tele"\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_4\n'
                '    const-string v0, "rear_ultra_tele"\n'
                '\n'
                '    return-object v0\n'
                '\n'
                '    :pswitch_data_0\n'
                '    .packed-switch 0x0\n'
                '        :pswitch_0\n'
                '        :pswitch_1\n'
                '        :pswitch_2\n'
                '        :pswitch_3\n'
                '        :pswitch_4\n'
                '    .end packed-switch\n',
            )

        if smali.match('*/s7/j.smali'):
            fixed = re.sub(
                r'(?ms)^(\s*)invoke-interface \{v0\}, Ljava/util/List;->size\(\)I\n'
                r'\n'
                r'\s*\.line 1062\n'
                r'\s*\.line 1063\n'
                r'\s*\.line 1064\n'
                r'\s*move-result v0\n'
                r'\n'
                r'\s*\.line 1065\n',
                r'\1move v0, v1\n\n    .line 1065\n',
                fixed,
                count=1,
            )

        if smali.match('*/tk/g.smali'):
            fixed = fixed.replace(
                '    :cond_c\n'
                '    :goto_4\n'
                '    iget-boolean p1, p0, Ltk/g;->S0:Z\n'
                '\n'
                '    .line 213\n'
                '    .line 214\n'
                '    if-eqz p1, :cond_f\n'
                '\n'
                '    .line 215\n',
                '    :cond_c\n'
                '    :goto_4\n'
                '    const/4 p1, 0x1\n'
                '\n'
                '    .line 213\n'
                '    .line 214\n'
                '    if-eqz p1, :cond_f\n'
                '\n'
                '    .line 215\n',
                1,
            )

        if smali.match('*/mm/d2.smali') or smali.match('*/mm/h2.smali') or smali.match('*/ai/a.smali'):
            fixed = re.sub(
                r'(?m)^\.implements Landroid/os/OplusKeyEventManager\$OnKeyEventObserver;\n',
                '',
                fixed,
            )

        if smali.match('*/mm/g2.smali'):
            fixed = _noop_smali_method(fixed, 'public final b(Landroid/app/Activity;)V')
            fixed = _noop_smali_method(fixed, 'public final c(Landroid/app/Activity;)V')

        if smali.match('*/mm/i2.smali'):
            fixed = _noop_smali_method(fixed, 'public final b(Landroid/app/Activity;)V')
            fixed = _noop_smali_method(fixed, 'public final c(Landroid/app/Activity;)V')

        if smali.match('*/ai/b.smali'):
            fixed = re.sub(
                r'(?ms)^(\s*)invoke-static \{\}, Landroid/os/OplusKeyEventManager;->getInstance\(\)Landroid/os/OplusKeyEventManager;\n'
                r'.*?^\s*invoke-virtual \{[^}]+\}, Landroid/os/OplusKeyEventManager;->[^\n]+\n'
                r'\s*move-result ([vp]\d+)',
                r'\1const/4 \2, 0x0',
                fixed,
            )
            fixed = re.sub(
                r'(?ms)^(\s*)invoke-static \{\}, Landroid/os/OplusKeyEventManager;->getInstance\(\)Landroid/os/OplusKeyEventManager;\n'
                r'.*?^\s*move-result-object ([vp]\d+)\n'
                r'.*?^\s*invoke-virtual \{[^}]+\}, Landroid/os/OplusKeyEventManager;->[^\n]+\n'
                r'.*?^\s*move-result ([vp]\d+)',
                r'\1const/4 \3, 0x0',
                fixed,
            )

        if smali.match('*/k6/l.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public constructor <init>()V',
                '    .locals 2\n'
                '\n'
                '    invoke-direct {p0}, Ljava/lang/Object;-><init>()V\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    iput-boolean v0, p0, Lk6/l;->a:Z\n'
                '\n'
                '    iput-boolean v0, p0, Lk6/l;->e:Z\n'
                '\n'
                '    iput-boolean v0, p0, Lk6/l;->f:Z\n'
                '\n'
                '    iput v0, p0, Lk6/l;->i:I\n'
                '\n'
                '    iput-boolean v0, p0, Lk6/l;->j:Z\n'
                '\n'
                '    const-wide/16 v0, 0x0\n'
                '\n'
                '    iput-wide v0, p0, Lk6/l;->k:J\n'
                '\n'
                '    return-void\n'
            )
            fixed = _noop_smali_method(fixed, 'public final a(JZ)V')
            fixed = _noop_smali_method(fixed, 'public final b()V')
            fixed = _noop_smali_method(fixed, 'public final c()V')
            fixed = _noop_smali_method(fixed, 'public final d(I)V')
            fixed = _noop_smali_method(fixed, 'public final e()V')
            fixed = _noop_smali_method(fixed, 'public final f()V')
            fixed = _noop_smali_method(fixed, 'public final g(II)V')

        if smali.match('*/k6/l$a.smali'):
            fixed = _noop_smali_method(fixed, 'public final handleMessage(Landroid/os/Message;)V')

        if smali.match('*/p3/a.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static a(Landroid/content/Context;)Ljava/lang/Object;',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return-object v0\n'
            )
            fixed = _replace_smali_method(
                fixed,
                'public static b(IIII)I',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n'
            )
            fixed = _replace_smali_method(
                fixed,
                'public static c()Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n'
            )
            fixed = _noop_smali_method(fixed, 'public static d(Landroid/content/Context;)V')
            fixed = _noop_smali_method(fixed, 'public static e(Ljava/lang/Object;IIIII)V')

        if smali.match('*/eo/j0.smali'):
            fixed = _noop_smali_method(fixed, 'public final b()V')

        if smali.match('*/eo/j0$a.smali') or smali.match('*/com/oplus/camera/feature/out/screen/capture/MultiDisplayManager$e.smali'):
            fixed = _noop_smali_method(fixed, 'public final onActivityEnter(Ljava/lang/Object;)V')
            fixed = _noop_smali_method(fixed, 'public final onActivityExit(Ljava/lang/Object;)V')
            fixed = _noop_smali_method(fixed, 'public final onAppEnter(Ljava/lang/Object;)V')
            fixed = _noop_smali_method(fixed, 'public final onAppExit(Ljava/lang/Object;)V')

        if smali.match('*/eo/s1.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public final a(Landroid/app/Activity;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )
            fixed = _noop_smali_method(fixed, 'public final c(Landroid/app/Activity;Lvj/d;)V')
            fixed = _noop_smali_method(fixed, 'public final d()V')
            fixed = _noop_smali_method(fixed, 'public final e()V')

        if smali.match('*/com/oplus/camera/feature/out/screen/capture/MultiDisplayManager.smali'):
            fixed = _noop_smali_method(fixed, 'public h(Landroid/content/Context;)V')

        if smali.match('*/com/oplus/camera/CameraManager.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static V0()Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public final m1(Z)V',
                '    .locals 1\n'
                '\n'
                '    iput-boolean p1, p0, Lcom/oplus/camera/CameraManager;->l0:Z\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    iput-boolean v0, p0, Lcom/oplus/camera/CameraManager;->m0:Z\n'
                '\n'
                '    return-void\n',
            )
            fixed = _noop_smali_method(fixed, 'public final F6()V')

        if False and smali.match('*/com/oplus/ocs/camera/CameraDeviceAdapterV2.smali'):
            fixed = fixed.replace(
                '.field private mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n',
                '.field private static sOp15LastPreviewAssistCallback:Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;\n'
                '\n'
                '.field private static sOp15LastPreviewCallback:Lcom/oplus/ocs/camera/CameraPreviewCallback;\n'
                '\n'
                '.field private static sOp15LastPreviewHandler:Landroid/os/Handler;\n'
                '\n'
                '.field private static sOp15LastPreviewSurfaces:Ljava/util/Map;\n'
                '\n'
                '.field private static sOp15LastSdkConfig:Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '.field private mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n',
                1,
            )
            fixed = _replace_smali_method(
                fixed,
                'public constructor <init>(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V',
                '    .locals 0\n'
                '\n'
                '    invoke-direct {p0}, Lcom/oplus/ocs/camera/CameraDeviceAdapter;-><init>()V\n'
                '\n'
                '    iput-object p1, p0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n'
                '\n'
                '    return-void\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public configure(Lcom/oplus/ocs/camera/CameraDeviceConfig;)V',
                '    .locals 4\n'
                '\n'
                '    iget-object v0, p0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n'
                '\n'
                '    if-eqz v0, :cond_0\n'
                '\n'
                '    invoke-virtual {p1}, Lcom/oplus/ocs/camera/CameraDeviceConfig;->getConfig()Ljava/lang/Object;\n'
                '\n'
                '    move-result-object v0\n'
                '\n'
                '    instance-of v0, v0, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    if-eqz v0, :cond_0\n'
                '\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n'
                '\n'
                '    invoke-virtual {p1}, Lcom/oplus/ocs/camera/CameraDeviceConfig;->getConfig()Ljava/lang/Object;\n'
                '\n'
                '    move-result-object p1\n'
                '\n'
                '    check-cast p1, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    sput-object p1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastSdkConfig:Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    invoke-interface {p0, p1}, Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;->configure(Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;)V\n'
                '\n'
                '    sget-object p1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewSurfaces:Ljava/util/Map;\n'
                '\n'
                '    if-eqz p1, :cond_0\n'
                '\n'
                '    sget-object v0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewCallback:Lcom/oplus/ocs/camera/CameraPreviewCallback;\n'
                '\n'
                '    if-eqz v0, :cond_0\n'
                '\n'
                '    sget-object v1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewHandler:Landroid/os/Handler;\n'
                '\n'
                '    if-eqz v1, :cond_0\n'
                '\n'
                '    const-string v2, "OP15Preview"\n'
                '\n'
                '    const-string v3, "configure replay cached startPreview"\n'
                '\n'
                '    invoke-static {v2, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v2\n'
                '\n'
                '    new-instance v2, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;\n'
                '\n'
                '    invoke-direct {v2, v0}, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewCallback;)V\n'
                '\n'
                '    sget-object v0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewAssistCallback:Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;\n'
                '\n'
                '    new-instance v3, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;\n'
                '\n'
                '    invoke-direct {v3, v0}, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;)V\n'
                '\n'
                '    invoke-interface {p0, p1, v2, v1, v3}, Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;->startPreview(Ljava/util/Map;Lcom/oplus/ocs/camera/appinterface/CameraPreviewCallbackAdapter;Landroid/os/Handler;Lcom/oplus/ocs/camera/appinterface/CameraPreviewAssistCallbackAdapter;)V\n'
                '\n'
                '    :cond_0\n'
                '    return-void\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public startPreview(Ljava/util/Map;Lcom/oplus/ocs/camera/CameraPreviewCallback;Landroid/os/Handler;Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;)V',
                '    .locals 1\n'
                '    .annotation system Ldalvik/annotation/Signature;\n'
                '        value = {\n'
                '            "(",\n'
                '            "Ljava/util/Map<",\n'
                '            "Ljava/lang/String;",\n'
                '            "Landroid/view/Surface;",\n'
                '            ">;",\n'
                '            "Lcom/oplus/ocs/camera/CameraPreviewCallback;",\n'
                '            "Landroid/os/Handler;",\n'
                '            "Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;",\n'
                '            ")V"\n'
                '        }\n'
                '    .end annotation\n'
                '\n'
                '    sput-object p1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewSurfaces:Ljava/util/Map;\n'
                '\n'
                '    sput-object p2, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewCallback:Lcom/oplus/ocs/camera/CameraPreviewCallback;\n'
                '\n'
                '    sput-object p3, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewHandler:Landroid/os/Handler;\n'
                '\n'
                '    sput-object p4, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewAssistCallback:Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;\n'
                '\n'
                '    const-string v0, "OP15Preview"\n'
                '\n'
                '    const-string p2, "cache startPreview args"\n'
                '\n'
                '    invoke-static {v0, p2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p2\n'
                '\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n'
                '\n'
                '    if-eqz p0, :cond_0\n'
                '\n'
                '    new-instance v0, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;\n'
                '\n'
                '    sget-object p2, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewCallback:Lcom/oplus/ocs/camera/CameraPreviewCallback;\n'
                '\n'
                '    invoke-direct {v0, p2}, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewCallback;)V\n'
                '\n'
                '    new-instance p2, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;\n'
                '\n'
                '    invoke-direct {p2, p4}, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;)V\n'
                '\n'
                '    invoke-interface {p0, p1, v0, p3, p2}, Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;->startPreview(Ljava/util/Map;Lcom/oplus/ocs/camera/appinterface/CameraPreviewCallbackAdapter;Landroid/os/Handler;Lcom/oplus/ocs/camera/appinterface/CameraPreviewAssistCallbackAdapter;)V\n'
                '\n'
                '    :cond_0\n'
                '    return-void\n',
            )
            fixed = fixed.replace(
                '\n.method public resumeRecording()V\n',
                '\n.method public op15ReplayCachedPreview()V\n'
                '    .locals 5\n'
                '\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->mCameraDeviceInterface:Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;\n'
                '\n'
                '    if-eqz p0, :cond_0\n'
                '\n'
                '    sget-object v0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastSdkConfig:Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    if-eqz v0, :cond_op15_no_config\n'
                '\n'
                '    const-string v3, "OP15Preview"\n'
                '\n'
                '    const-string v4, "onOpened replay cached configure"\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    invoke-interface {p0, v0}, Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;->configure(Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;)V\n'
                '\n'
                '    :cond_op15_no_config\n'
                '    sget-object v0, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewSurfaces:Ljava/util/Map;\n'
                '\n'
                '    if-eqz v0, :cond_0\n'
                '\n'
                '    sget-object v1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewCallback:Lcom/oplus/ocs/camera/CameraPreviewCallback;\n'
                '\n'
                '    if-eqz v1, :cond_0\n'
                '\n'
                '    sget-object v2, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewHandler:Landroid/os/Handler;\n'
                '\n'
                '    if-eqz v2, :cond_0\n'
                '\n'
                '    const-string v3, "OP15Preview"\n'
                '\n'
                '    const-string v4, "onOpened replay cached startPreview"\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    new-instance v3, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;\n'
                '\n'
                '    invoke-direct {v3, v1}, Lcom/oplus/ocs/camera/CameraPreviewCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewCallback;)V\n'
                '\n'
                '    sget-object v1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;->sOp15LastPreviewAssistCallback:Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;\n'
                '\n'
                '    new-instance v4, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;\n'
                '\n'
                '    invoke-direct {v4, v1}, Lcom/oplus/ocs/camera/CameraPreviewAssistCallbackAdapterV2;-><init>(Lcom/oplus/ocs/camera/CameraPreviewAssistCallback;)V\n'
                '\n'
                '    invoke-interface {p0, v0, v3, v2, v4}, Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;->startPreview(Ljava/util/Map;Lcom/oplus/ocs/camera/appinterface/CameraPreviewCallbackAdapter;Landroid/os/Handler;Lcom/oplus/ocs/camera/appinterface/CameraPreviewAssistCallbackAdapter;)V\n'
                '\n'
                '    :cond_0\n'
                '    return-void\n'
                '.end method\n'
                '\n.method public resumeRecording()V\n',
                1,
            )

        if False and smali.match('*/com/oplus/ocs/camera/CameraStateCallbackAdapterV2.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public onCameraOpened(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V',
                '    .locals 4\n'
                '\n'
                '    invoke-super {p0, p1}, Lcom/oplus/ocs/camera/appinterface/CameraStateCallbackAdapter;->onCameraOpened(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V\n'
                '\n'
                '    const-string v0, "OP15Unit"\n'
                '\n'
                '    new-instance v1, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v2, "V2 onCameraOpened legacyCallback="\n'
                '\n'
                '    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    iget-object v2, p0, Lcom/oplus/ocs/camera/CameraStateCallbackAdapterV2;->mCameraStateCallback:Lcom/oplus/ocs/camera/CameraStateCallback;\n'
                '\n'
                '    if-eqz v2, :cond_op15_null_callback\n'
                '\n'
                '    invoke-virtual {v2}, Ljava/lang/Object;->getClass()Ljava/lang/Class;\n'
                '\n'
                '    move-result-object v3\n'
                '\n'
                '    invoke-virtual {v3}, Ljava/lang/Class;->getName()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v3\n'
                '\n'
                '    goto :goto_op15_log_callback\n'
                '\n'
                '    :cond_op15_null_callback\n'
                '    const-string v3, "null"\n'
                '\n'
                '    :goto_op15_log_callback\n'
                '    invoke-virtual {v1, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/CameraStateCallbackAdapterV2;->mCameraStateCallback:Lcom/oplus/ocs/camera/CameraStateCallback;\n'
                '\n'
                '    if-eqz p0, :cond_0\n'
                '\n'
                '    new-instance v0, Lcom/oplus/ocs/camera/CameraDevice;\n'
                '\n'
                '    new-instance v1, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;\n'
                '\n'
                '    invoke-direct {v1, p1}, Lcom/oplus/ocs/camera/CameraDeviceAdapterV2;-><init>(Lcom/oplus/ocs/camera/appinterface/CameraDeviceInterface;)V\n'
                '\n'
                '    invoke-direct {v0, v1}, Lcom/oplus/ocs/camera/CameraDevice;-><init>(Lcom/oplus/ocs/camera/CameraDeviceAdapter;)V\n'
                '\n'
                '    invoke-virtual {p0, v0}, Lcom/oplus/ocs/camera/CameraStateCallback;->onCameraOpened(Lcom/oplus/ocs/camera/CameraDevice;)V\n'
                '\n'
                '    :cond_0\n'
                '    return-void\n',
            )

        if smali.match('*/androidx/window/layout/a.smali'):
            fixed = fixed.replace(
                '    :pswitch_c\n'
                '    iget-object v0, p0, Landroidx/window/layout/a;->b:Ljava/lang/Object;\n',
                '    :pswitch_c\n'
                '    const-string v13, "OP15Switch"\n'
                '\n'
                '    const-string v14, "layout/a camera-open runnable entry"\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    iget-object v0, p0, Landroidx/window/layout/a;->b:Ljava/lang/Object;\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object v1, v0, Ls7/c1;->b:Ls7/b1;\n'
                '\n'
                '    .line 1450\n'
                '    .line 1451\n'
                '    iget-object v1, v1, Ls7/b1;->b:Ls7/v;\n'
                '\n'
                '    .line 1452\n'
                '    .line 1453\n'
                '    if-eqz v1, :cond_19\n',
                '    iget-object v1, v0, Ls7/c1;->b:Ls7/b1;\n'
                '\n'
                '    .line 1450\n'
                '    .line 1451\n'
                '    iget-object v1, v1, Ls7/b1;->b:Ls7/v;\n'
                '\n'
                '    .line 1452\n'
                '    .line 1453\n'
                '    if-eqz v1, :cond_op15_layout_null_device\n'
                '\n'
                '    goto :goto_op15_layout_has_device\n'
                '\n'
                '    :cond_op15_layout_null_device\n'
                '    const-string v13, "OP15Switch"\n'
                '\n'
                '    const-string v14, "layout/a skip: b1 camera wrapper is null"\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    goto :cond_19\n'
                '\n'
                '    :goto_op15_layout_has_device\n',
                1,
            )
            fixed = fixed.replace(
                '    iget v0, v0, Ls7/b1;->t:I\n'
                '\n'
                '    .line 1460\n'
                '    .line 1461\n'
                '    invoke-interface {v1, p0, v0}, Ls7/x$d;->f(Lcom/oplus/ocs/camera/CameraDevice;I)V\n',
                '    iget v0, v0, Ls7/b1;->t:I\n'
                '\n'
                '    const-string v13, "OP15Switch"\n'
                '\n'
                '    new-instance v14, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v12, "layout/a dispatch app onCameraOpened cameraId="\n'
                '\n'
                '    invoke-direct {v14, v12}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v14, v0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v14}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v14\n'
                '\n'
                '    invoke-static {v13, v14}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v13\n'
                '\n'
                '    .line 1460\n'
                '    .line 1461\n'
                '    invoke-interface {v1, p0, v0}, Ls7/x$d;->f(Lcom/oplus/ocs/camera/CameraDevice;I)V\n',
                1,
            )

        if smali.match('*/s7/c1.smali'):
            fixed = fixed.replace(
                '.method public final onCameraOpened(Lcom/oplus/ocs/camera/CameraDevice;)V\n'
                '    .locals 4\n',
                '.method public final onCameraOpened(Lcom/oplus/ocs/camera/CameraDevice;)V\n'
                '    .locals 6\n',
                1,
            )
            fixed = fixed.replace(
                '.method public final onCameraClosed()V\n'
                '    .locals 5\n',
                '.method public final onCameraClosed()V\n'
                '    .locals 5\n'
                '\n'
                '    const-string v0, "OP15Close"\n'
                '\n'
                '    const-string v1, "c1.onCameraClosed entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p0, v3, Ls7/b1;->p:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 67\n'
                '    .line 68\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    .line 69\n',
                '    iget-object p0, v3, Ls7/b1;->p:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 67\n'
                '    .line 68\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    const-string p0, "OP15Close"\n'
                '\n'
                '    const-string v1, "c1.onCameraClosed opened n/o/p"\n'
                '\n'
                '    invoke-static {p0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 69\n',
                1,
            )
            fixed = fixed.replace(
                '.method public final onSessionConfigured()V\n'
                '    .locals 3\n',
                '.method public final onSessionConfigured()V\n'
                '    .locals 3\n'
                '\n'
                '    const-string v1, "OP15Preview"\n'
                '\n'
                '    const-string v2, "c1 onSessionConfigured opens b1.o"\n'
                '\n'
                '    invoke-static {v1, v2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v1\n',
                1,
            )
            fixed = fixed.replace(
                '    iput v1, v0, Ls7/b1;->t:I\n'
                '\n'
                '    .line 47\n'
                '    .line 48\n'
                '    new-instance v1, Landroidx/window/embedding/c;\n'
                '\n'
                '    .line 49\n'
                '    .line 50\n'
                '    invoke-direct {v1, v2, p0, p1}, Landroidx/window/embedding/c;-><init>(ILjava/lang/Object;Ljava/lang/Object;)V\n'
                '\n'
                '    .line 51\n'
                '    .line 52\n'
                '    .line 53\n'
                '    invoke-virtual {v0, v1}, Ls7/b1;->G(Ljava/lang/Runnable;)V\n'
                '\n'
                '    .line 54\n'
                '    .line 55\n'
                '    .line 56\n'
                '    iget-object v1, v0, Ls7/b1;->v:Ls7/b1$a;\n'
                '\n'
                '    .line 57\n'
                '    .line 58\n'
                '    invoke-virtual {v1}, Lx6/c;->d()Landroid/os/Handler;\n'
                '\n'
                '    .line 59\n'
                '    .line 60\n'
                '    .line 61\n'
                '    move-result-object v1\n'
                '\n'
                '    .line 62\n'
                '    new-instance v3, Landroidx/window/layout/a;\n'
                '\n'
                '    .line 63\n'
                '    .line 64\n'
                '    invoke-direct {v3, v2, p0, p1}, Landroidx/window/layout/a;-><init>(ILjava/lang/Object;Ljava/lang/Object;)V\n'
                '\n'
                '    .line 65\n'
                '    .line 66\n'
                '    .line 67\n'
                '    invoke-virtual {v1, v3}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z\n'
                '\n'
                '    .line 68\n',
                '    iput v1, v0, Ls7/b1;->t:I\n'
                '\n'
                '    .line 47\n'
                '    .line 48\n'
                '    new-instance v1, Landroidx/window/embedding/c;\n'
                '\n'
                '    invoke-direct {v1, v2, p0, p1}, Landroidx/window/embedding/c;-><init>(ILjava/lang/Object;Ljava/lang/Object;)V\n'
                '\n'
                '    invoke-virtual {v0, v1}, Ls7/b1;->G(Ljava/lang/Runnable;)V\n'
                '\n'
                '    const-string v1, "OP15Switch"\n'
                '\n'
                '    const-string v3, "c1 initialized b1.G before camera-open dispatch"\n'
                '\n'
                '    invoke-static {v1, v3}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v1\n'
                '\n'
                '    iget-object v1, v0, Ls7/b1;->v:Ls7/b1$a;\n'
                '\n'
                '    invoke-virtual {v1}, Lx6/c;->d()Landroid/os/Handler;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    new-instance v3, Landroidx/window/layout/a;\n'
                '\n'
                '    invoke-direct {v3, v2, p0, p1}, Landroidx/window/layout/a;-><init>(ILjava/lang/Object;Ljava/lang/Object;)V\n'
                '\n'
                '    invoke-virtual {v1, v3}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z\n'
                '\n'
                '    move-result v3\n'
                '\n'
                '    const-string v4, "OP15Switch"\n'
                '\n'
                '    new-instance v5, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string p0, "c1 posted layout/a result="\n'
                '\n'
                '    invoke-direct {v5, p0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v5, v3}, Ljava/lang/StringBuilder;->append(Z)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string p0, " handler="\n'
                '\n'
                '    invoke-virtual {v5, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v5, v1}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string p0, " looper="\n'
                '\n'
                '    invoke-virtual {v5, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v1}, Landroid/os/Handler;->getLooper()Landroid/os/Looper;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    invoke-virtual {v5, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v5}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    invoke-static {v4, p0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 68\n',
                1,
            )

        if smali.match('*/s7/c1$a.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 0\n'
                '\n'
                '    .line 1\n'
                '    iget-object p0, p0, Ls7/c1$a;->a:Ls7/c1;\n'
                '\n'
                '    .line 2\n'
                '    .line 3\n'
                '    iget-object p0, p0, Ls7/c1;->b:Ls7/b1;\n'
                '\n'
                '    .line 4\n'
                '    .line 5\n'
                '    iget-object p0, p0, Ls7/b1;->z:Ls7/x$d;\n'
                '\n'
                '    .line 6\n'
                '    .line 7\n'
                '    invoke-interface {p0}, Ls7/x$d;->a()V\n'
                '\n'
                '    .line 8\n'
                '    .line 9\n'
                '    .line 10\n'
                '    return-void\n'
                '.end method',
                '.method public final run()V\n'
                '    .locals 2\n'
                '\n'
                '    const-string v0, "OP15Close"\n'
                '\n'
                '    const-string v1, "c1$a run entry"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    .line 1\n'
                '    iget-object p0, p0, Ls7/c1$a;->a:Ls7/c1;\n'
                '\n'
                '    .line 2\n'
                '    .line 3\n'
                '    iget-object p0, p0, Ls7/c1;->b:Ls7/b1;\n'
                '\n'
                '    .line 4\n'
                '    .line 5\n'
                '    iget-object p0, p0, Ls7/b1;->z:Ls7/x$d;\n'
                '\n'
                '    const-string v0, "OP15Close"\n'
                '\n'
                '    const-string v1, "c1$a before z.a"\n'
                '\n'
                '    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v0\n'
                '\n'
                '    .line 6\n'
                '    .line 7\n'
                '    invoke-interface {p0}, Ls7/x$d;->a()V\n'
                '\n'
                '    const-string p0, "OP15Close"\n'
                '\n'
                '    const-string v0, "c1$a after z.a"\n'
                '\n'
                '    invoke-static {p0, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    .line 8\n'
                '    .line 9\n'
                '    .line 10\n'
                '    return-void\n'
                '.end method',
                1,
            )

        if smali.match('*/x6/z.smali'):
            fixed = fixed.replace(
                '.method public final a(Ljava/lang/String;Ljava/lang/Runnable;)V\n'
                '    .locals 1\n',
                '.method public final a(Ljava/lang/String;Ljava/lang/Runnable;)V\n'
                '    .locals 4\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-static {p1}, Ljava/util/Objects;->requireNonNull(Ljava/lang/Object;)Ljava/lang/Object;\n',
                '    const-string v1, "OP15TaskBus"\n'
                '\n'
                '    new-instance v2, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v3, "schedule task="\n'
                '\n'
                '    invoke-direct {v2, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v2, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v2\n'
                '\n'
                '    invoke-static {v1, v2}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v1\n'
                '\n'
                '    invoke-static {p1}, Ljava/util/Objects;->requireNonNull(Ljava/lang/Object;)Ljava/lang/Object;\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p0, p0, Lx6/z;->a:Lx6/z$a;\n'
                '\n'
                '    .line 10\n'
                '    .line 11\n'
                '    invoke-virtual {p0, v0}, Ljava/util/concurrent/ThreadPoolExecutor;->execute(Ljava/lang/Runnable;)V\n',
                '    iget-object p0, p0, Lx6/z;->a:Lx6/z$a;\n'
                '\n'
                '    .line 10\n'
                '    .line 11\n'
                '    invoke-virtual {p0, v0}, Ljava/util/concurrent/ThreadPoolExecutor;->execute(Ljava/lang/Runnable;)V\n'
                '\n'
                '    const-string p0, "OP15TaskBus"\n'
                '\n'
                '    const-string p1, "execute accepted"\n'
                '\n'
                '    invoke-static {p0, p1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n',
                1,
            )

        if smali.match('*/x6/z$d.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 3\n',
                '.method public final run()V\n'
                '    .locals 5\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object v0, p0, Lx6/z$d;->b:Ljava/lang/String;\n',
                '    iget-object v0, p0, Lx6/z$d;->b:Ljava/lang/String;\n'
                '\n'
                '    const-string v3, "OP15TaskBus"\n'
                '\n'
                '    new-instance v4, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v1, "run start task="\n'
                '\n'
                '    invoke-direct {v4, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v4, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v4}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v4\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n',
                1,
            )
            fixed = fixed.replace(
                '    invoke-interface {v1}, Ljava/lang/Runnable;->run()V\n',
                '    invoke-interface {v1}, Ljava/lang/Runnable;->run()V\n'
                '\n'
                '    const-string v3, "OP15TaskBus"\n'
                '\n'
                '    new-instance v4, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v1, "run end task="\n'
                '\n'
                '    invoke-direct {v4, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-virtual {v4, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v4}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v4\n'
                '\n'
                '    invoke-static {v3, v4}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v3\n',
                1,
            )

        if smali.match('*/vj/i.smali'):
            fixed = fixed.replace(
                '.method public final run()V\n'
                '    .locals 10\n',
                '.method public final run()V\n'
                '    .locals 13\n'
                '\n'
                '    const-string v10, "OP15Preview"\n'
                '\n'
                '    const-string v11, "vj/i run entry"\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n',
                1,
            )
            fixed = fixed.replace(
                '    iget-object p0, v0, Lvj/k;->L:Landroid/os/ConditionVariable;\n'
                '\n'
                '    .line 370\n'
                '    .line 371\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->open()V\n',
                '    iget-object p0, v0, Lvj/k;->L:Landroid/os/ConditionVariable;\n'
                '\n'
                '    const-string v10, "OP15Preview"\n'
                '\n'
                '    new-instance v11, Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v12, "vj/i opening k="\n'
                '\n'
                '    invoke-direct {v11, v12}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V\n'
                '\n'
                '    invoke-static {v0}, Ljava/lang/System;->identityHashCode(Ljava/lang/Object;)I\n'
                '\n'
                '    move-result v12\n'
                '\n'
                '    invoke-virtual {v11, v12}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    const-string v12, " L="\n'
                '\n'
                '    invoke-virtual {v11, v12}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-static {p0}, Ljava/lang/System;->identityHashCode(Ljava/lang/Object;)I\n'
                '\n'
                '    move-result v12\n'
                '\n'
                '    invoke-virtual {v11, v12}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;\n'
                '\n'
                '    invoke-virtual {v11}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;\n'
                '\n'
                '    move-result-object v11\n'
                '\n'
                '    invoke-static {v10, v11}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result v10\n'
                '\n'
                '    .line 370\n'
                '    .line 371\n'
                '    invoke-virtual {p0}, Landroid/os/ConditionVariable;->open()V\n'
                '\n'
                '    const-string p0, "OP15Preview"\n'
                '\n'
                '    const-string v10, "vj/i opened L condition"\n'
                '\n'
                '    invoke-static {p0, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n',
                1,
            )

        if smali.match('*/com/oplus/ocs/camera/producer/mode/BaseMode.smali'):
            fixed = fixed.replace(
                '    check-cast p2, Lcom/oplus/ocs/camera/common/util/ApsRequestTag;\n'
                '\n'
                '    iput-object p2, v2, Lcom/oplus/ocs/camera/common/util/CameraRequestTag;->mApsRequestTag:Lcom/oplus/ocs/camera/common/util/ApsRequestTag;\n',
                '    check-cast p2, Lcom/oplus/ocs/camera/common/util/ApsRequestTag;\n'
                '\n'
                '    if-nez p2, :cond_op15_aps_tag_ready\n'
                '\n'
                '    new-instance p2, Lcom/oplus/ocs/camera/common/util/ApsRequestTag;\n'
                '\n'
                '    invoke-direct {p2}, Lcom/oplus/ocs/camera/common/util/ApsRequestTag;-><init>()V\n'
                '\n'
                '    iget-object v6, p0, Lcom/oplus/ocs/camera/producer/mode/BaseMode;->mTagMap:Ljava/util/Map;\n'
                '\n'
                '    invoke-interface {v6, p1, p2}, Ljava/util/Map;->put(Ljava/lang/Object;Ljava/lang/Object;)Ljava/lang/Object;\n'
                '\n'
                '    move-result-object v6\n'
                '\n'
                '    :cond_op15_aps_tag_ready\n'
                '    iput-object p2, v2, Lcom/oplus/ocs/camera/common/util/CameraRequestTag;->mApsRequestTag:Lcom/oplus/ocs/camera/common/util/ApsRequestTag;\n',
                1,
            )
            fixed = fixed.replace(
                '    check-cast p2, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    .line 1725\n'
                '    invoke-virtual {p2}, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;->getPictureSurfaces()Ljava/util/List;\n',
                '    check-cast p2, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    if-eqz p2, :cond_60\n'
                '\n'
                '    .line 1725\n'
                '    invoke-virtual {p2}, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;->getPictureSurfaces()Ljava/util/List;\n',
                1,
            )
            fixed = _replace_smali_method(
                fixed,
                'final getConfigureParameter(Ljava/lang/String;)Lcom/oplus/ocs/camera/metadata/parameter/Parameter;',
                '    .locals 2\n'
                '\n'
                '    iget-object p0, p0, Lcom/oplus/ocs/camera/producer/mode/BaseMode;->mConfigMap:Ljava/util/concurrent/ConcurrentHashMap;\n'
                '\n'
                '    invoke-virtual {p0, p1}, Ljava/util/concurrent/ConcurrentHashMap;->get(Ljava/lang/Object;)Ljava/lang/Object;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    check-cast p0, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;\n'
                '\n'
                '    if-eqz p0, :cond_0\n'
                '\n'
                '    invoke-virtual {p0}, Lcom/oplus/ocs/camera/common/parameter/SdkCameraDeviceConfig;->getConfigureParameter()Lcom/oplus/ocs/camera/metadata/parameter/Parameter;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    return-object p0\n'
                '\n'
                '    :cond_0\n'
                '    const-string p0, "OP15Preview"\n'
                '\n'
                '    const-string p1, "missing config, using empty configure parameter"\n'
                '\n'
                '    invoke-static {p0, p1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I\n'
                '\n'
                '    move-result p0\n'
                '\n'
                '    new-instance p0, Lcom/oplus/ocs/camera/metadata/parameter/ConfigureParameter$Builder;\n'
                '\n'
                '    invoke-direct {p0}, Lcom/oplus/ocs/camera/metadata/parameter/ConfigureParameter$Builder;-><init>()V\n'
                '\n'
                '    invoke-virtual {p0}, Lcom/oplus/ocs/camera/metadata/parameter/ConfigureParameter$Builder;->build()Lcom/oplus/ocs/camera/metadata/parameter/Parameter;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    return-object p0\n',
            )

        if smali.match('*/a7/l0.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static m(Ljava/lang/String;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/a7/u3.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static a(Landroid/content/Context;)Landroid/graphics/Typeface;',
                '    .locals 1\n'
                '\n'
                '    sget-object v0, Landroid/graphics/Typeface;->DEFAULT:Landroid/graphics/Typeface;\n'
                '\n'
                '    return-object v0\n',
            )

        if smali.match('*/j3/a.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static c(Landroid/content/res/Configuration;)Loplus/content/res/OplusExtraConfiguration;',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return-object v0\n',
            )

        fixed = re.sub(
            r'(?m)^(\s*)invoke-static \{[^}]+\}, Landroid/os/OplusManager;->onStamp\(Ljava/lang/String;Ljava/util/Map;\)V',
            r'\1nop',
            fixed,
        )

        if smali.match('*/pm/l1.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public final b()Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/l9/a.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static g(Landroid/bluetooth/BluetoothDevice;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )
            fixed = _replace_smali_method(
                fixed,
                'public static i(Landroid/bluetooth/BluetoothDevice;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/eo/a.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static b(I)I',
                '    .locals 1\n'
                '\n'
                '    invoke-static {}, Landroid/content/res/Resources;->getSystem()Landroid/content/res/Resources;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    invoke-virtual {p0}, Landroid/content/res/Resources;->getDisplayMetrics()Landroid/util/DisplayMetrics;\n'
                '\n'
                '    move-result-object p0\n'
                '\n'
                '    iget v0, p0, Landroid/util/DisplayMetrics;->densityDpi:I\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/com/oplus/camera/util/LayoutUtil.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public static x(Landroid/content/Context;)Z',
                '    .locals 1\n'
                '\n'
                '    const/4 v0, 0x0\n'
                '\n'
                '    return v0\n',
            )

        if smali.match('*/n3/h.smali'):
            fixed = _noop_smali_method(fixed, 'public static e(Landroid/view/View;IIIIII)V')

        if smali.match('*/com/coui/appcompat/dialog/widget/COUIAlertDialogMaxLinearLayout.smali'):
            fixed = _noop_smali_method(fixed, 'private setOutLineProviderInternal(Landroid/graphics/Outline;)V')

        if smali.match('*/com/coui/appcompat/button/COUIButton$a.smali'):
            fixed = _noop_smali_method(fixed, 'public final getOutline(Landroid/view/View;Landroid/graphics/Outline;)V')

        if smali.match('*/com/coui/appcompat/tooltips/COUIToolTips$g.smali'):
            fixed = _noop_smali_method(fixed, 'public final getOutline(Landroid/view/View;Landroid/graphics/Outline;)V')

        if smali.match('*/v7/d.smali'):
            fixed = _noop_smali_method(fixed, 'public final d(Lcom/oplus/camera/MyApplication;)V')
            fixed = _noop_smali_method(fixed, 'public final g()V')

        if smali.match('*/hk/d.smali'):
            fixed = _replace_smali_method(
                fixed,
                'public constructor <init>()V',
                '    .locals 3\n'
                '\n'
                '    invoke-direct {p0}, Ljava/lang/Object;-><init>()V\n'
                '\n'
                '    const/4 v0, 0x1\n'
                '\n'
                '    invoke-static {v0}, Ljava/util/concurrent/Executors;->newScheduledThreadPool(I)Ljava/util/concurrent/ScheduledExecutorService;\n'
                '\n'
                '    move-result-object v1\n'
                '\n'
                '    iput-object v1, p0, Lhk/d;->a:Ljava/util/concurrent/ScheduledExecutorService;\n'
                '\n'
                '    const/4 v1, 0x0\n'
                '\n'
                '    iput-object v1, p0, Lhk/d;->b:Ljava/lang/Object;\n'
                '\n'
                '    new-instance v1, Ljava/util/concurrent/atomic/AtomicInteger;\n'
                '\n'
                '    const/4 v2, 0x0\n'
                '\n'
                '    invoke-direct {v1, v2}, Ljava/util/concurrent/atomic/AtomicInteger;-><init>(I)V\n'
                '\n'
                '    iput-object v1, p0, Lhk/d;->d:Ljava/util/concurrent/atomic/AtomicInteger;\n'
                '\n'
                '    iput-boolean v0, p0, Lhk/d;->e:Z\n'
                '\n'
                '    iput-boolean v2, p0, Lhk/d;->f:Z\n'
                '\n'
                '    new-instance v0, Ljava/lang/Object;\n'
                '\n'
                '    invoke-direct {v0}, Ljava/lang/Object;-><init>()V\n'
                '\n'
                '    iput-object v0, p0, Lhk/d;->h:Ljava/lang/Object;\n'
                '\n'
                '    const/4 v0, -0x1\n'
                '\n'
                '    iput v0, p0, Lhk/d;->i:I\n'
                '\n'
                '    return-void\n',
            )
            fixed = re.sub(
                r'(?m)^(\s*)invoke-virtual \{[^}]+\}, Lcom/oplus/osense/OsenseResEventClient;->requestSceneAction\(Landroid/os/Bundle;\)V',
                r'\1nop',
                fixed,
            )
            fixed = fixed.replace(
                'Lcom/oplus/osense/OsenseResEventClient;',
                'Ljava/lang/Object;',
            )

        if fixed != data:
            smali.write_text(fixed, encoding='utf-8')

def blob_fixup_opluscamera_defer_job_count(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    smali = next(Path(tmp_dir).glob('smali*/ac/o0.smali'), None)
    if smali is None:
        return

    data = smali.read_text(encoding='utf-8')
    fixed = _replace_smali_method(
        data,
        'public final P()I',
        '    .locals 1\n'
        '\n'
        '    const/4 v0, 0x0\n'
        '\n'
        '    return v0\n',
    )
    if fixed != data:
        smali.write_text(fixed, encoding='utf-8')

def blob_fixup_camera_unit_op15_camera_type(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    smali = next(
        Path(tmp_dir).glob('smali*/com/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper.smali'),
        None,
    )
    if smali is None:
        return

    data = smali.read_text(encoding='utf-8')
    fixed = data.replace(
        '    const-class v2, [I\n'
        '\n'
        '    invoke-direct {v0, v1, v2}, Landroid/hardware/camera2/CameraCharacteristics$Key;-><init>(Ljava/lang/String;Ljava/lang/Class;)V\n'
        '\n'
        '    sput-object v0, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper;->KEY_CUSTOM_CAMERA_TYPE:Landroid/hardware/camera2/CameraCharacteristics$Key;\n',
        '    const-class v2, [I\n'
        '\n'
        '    const-class v3, [B\n'
        '\n'
        '    invoke-direct {v0, v1, v3}, Landroid/hardware/camera2/CameraCharacteristics$Key;-><init>(Ljava/lang/String;Ljava/lang/Class;)V\n'
        '\n'
        '    sput-object v0, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper;->KEY_CUSTOM_CAMERA_TYPE:Landroid/hardware/camera2/CameraCharacteristics$Key;\n',
        1,
    )
    fixed = fixed.replace(
        '    invoke-virtual {v1, p1}, Landroid/hardware/camera2/CameraCharacteristics;->get(Landroid/hardware/camera2/CameraCharacteristics$Key;)Ljava/lang/Object;\n'
        '\n'
        '    move-result-object v0\n'
        '    :try_end_0\n',
        '    invoke-virtual {v1, p1}, Landroid/hardware/camera2/CameraCharacteristics;->get(Landroid/hardware/camera2/CameraCharacteristics$Key;)Ljava/lang/Object;\n'
        '\n'
        '    move-result-object v0\n'
        '\n'
        '    sget-object v1, Lcom/oplus/ocs/camera/producer/info/CameraCharacteristicsWrapper;->KEY_CUSTOM_CAMERA_TYPE:Landroid/hardware/camera2/CameraCharacteristics$Key;\n'
        '\n'
        '    if-ne p1, v1, :cond_op15_camera_type_done\n'
        '\n'
        '    instance-of v1, v0, [B\n'
        '\n'
        '    if-eqz v1, :cond_op15_camera_type_done\n'
        '\n'
        '    check-cast v0, [B\n'
        '\n'
        '    array-length v1, v0\n'
        '\n'
        '    new-array v1, v1, [I\n'
        '\n'
        '    const/4 v2, 0x0\n'
        '\n'
        '    :goto_op15_camera_type_loop\n'
        '    array-length v3, v0\n'
        '\n'
        '    if-ge v2, v3, :cond_op15_camera_type_converted\n'
        '\n'
        '    aget-byte v3, v0, v2\n'
        '\n'
        '    and-int/lit16 v3, v3, 0xff\n'
        '\n'
        '    aput v3, v1, v2\n'
        '\n'
        '    add-int/lit8 v2, v2, 0x1\n'
        '\n'
        '    goto :goto_op15_camera_type_loop\n'
        '\n'
        '    :cond_op15_camera_type_converted\n'
        '    move-object v0, v1\n'
        '\n'
        '    :cond_op15_camera_type_done\n'
        '    :try_end_0\n',
        1,
    )
    fixed = fixed.replace(
        '    move-result-object p0\n'
        '\n'
        '    check-cast p0, [I\n'
        '\n'
        '    if-eqz p0, :cond_0\n',
        '    move-result-object p0\n'
        '\n'
        '    if-eqz p0, :cond_0\n',
        1,
    )
    if fixed != data:
        smali.write_text(fixed, encoding='utf-8')

def blob_fixup_camera_unit_sdk_runtime(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    replacements = {
        'com/google/oplus/protobuf/ExtensionRegistryLite.smali': (
            ('.field private static volatile eagerlyParseMessageSets:Z = false',
             '.field private static volatile eagerlyParseMessageSets:Z'),
        ),
        'com/oplus/camera/hdrtransform/HdrTransformPlatform.smali': (
            ('.field private static sAlgoExists:Z = false',
             '.field private static sAlgoExists:Z'),
            ('.field private static sLibraryLoaded:Z = false',
             '.field private static sLibraryLoaded:Z'),
        ),
        'com/oplus/ocs/camera/UxThreadPool.smali': (
            ('.field private static sThreadUxMap:Landroid/util/SparseArray; = null',
             '.field private static sThreadUxMap:Landroid/util/SparseArray;'),
            ('.field private static sbHasSetUx:Z = false',
             '.field private static sbHasSetUx:Z'),
        ),
        'com/oplus/ocs/camera/common/parameter/apsadapter/ApsHelper.smali': (
            ('.field private static bInit:Z = false',
             '.field private static bInit:Z'),
        ),
        'com/oplus/ocs/camera/common/util/OsenseKeyThreadHelper.smali': (
            ('.field private static sOsenseInit:Z = false',
             '.field private static sOsenseInit:Z'),
        ),
        'com/oplus/ocs/camera/consumer/ApsDataConvert.smali': (
            ('.field private static sbUnderWaterVideoStatus:Z = false',
             '.field private static sbUnderWaterVideoStatus:Z'),
        ),
        'com/oplus/ocs/camera/consumer/apsAdapter/ALog.smali': (
            ('.field private static volatile sEnable:Z = false',
             '.field private static volatile sEnable:Z'),
            ('.field private static volatile sJNILoadFailed:Z = false',
             '.field private static volatile sJNILoadFailed:Z'),
            ('.field private static volatile sLogEncryptEnable:Z = false',
             '.field private static volatile sLogEncryptEnable:Z'),
        ),
        'com/oplus/statistics/util/LogUtil.smali': (
            ('.field private static isDebug:Z = false',
             '.field private static isDebug:Z'),
        ),
    }

    for relative, pairs in replacements.items():
        smali = next(Path(tmp_dir).glob(f'smali*/{relative}'), None)
        if smali is None:
            continue
        data = smali.read_text(encoding='utf-8')
        fixed = data
        for old, new in pairs:
            fixed = fixed.replace(old, new, 1)
        if fixed != data:
            smali.write_text(fixed, encoding='utf-8')

    smali = next(Path(tmp_dir).glob('smali*/com/oplus/ocs/camera/producer/mode/BaseMode.smali'), None)
    if smali is None:
        return

    data = smali.read_text(encoding='utf-8')
    fixed = _replace_smali_method(
        data,
        'public isSensorModeNeedWait(II)Z',
        '    .locals 1\n'
        '\n'
        '    const/4 v0, 0x0\n'
        '\n'
        '    return v0\n',
    )
    sat_identity_pattern = re.compile(
        r'(    invoke-static \{\}, Lcom/oplus/ocs/camera/common/util/Util;->isSystemCamera\(\)Z\n'
        r'\n'
        r'    move-result p2\n'
        r'\n)'
        r'    if-nez p2, (:cond_[0-9a-f]+)\n'
        r'\n'
        r'(    invoke-virtual \{p0, p3\}, Lcom/oplus/ocs/camera/producer/mode/BaseMode;->useOplusCameraCase\(Ljava/lang/String;\)Z\n'
        r'\n'
        r'    move-result p2\n'
        r'\n'
        r'    if-eqz p2, \2\n'
        r'\n'
        r'(?:    \.line \d+\n)?'
        r'    sget-object p2, Lcom/oplus/ocs/camera/metadata/UConfigureKeys;->IS_OPLUS_PACKAGE:Lcom/oplus/ocs/camera/metadata/RequestKey;\n)'
    )
    fixed, sat_count = sat_identity_pattern.subn(r'\1    nop\n\n\3', fixed, count=1)
    if sat_count != 1 and 'UConfigureKeys;->IS_OPLUS_PACKAGE' in fixed and 'useOplusCameraCase(Ljava/lang/String;)Z' in fixed:
        raise ValueError('com.oplus.camera.unit.sdk.jar BaseMode SAT identity guard pattern not found exactly once')
    if fixed != data:
        smali.write_text(fixed, encoding='utf-8')

def blob_fixup_camera_unit_facebeauty_probe_path(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Re-point the guarded ProductJni probe from /product/lib64 to /system_ext/lib64.
    if tmp_dir is None:
        return

    # COS 16 hardcodes the full path in OplusFaceBeautyPreview.
    old = '/product/lib64/libApsFaceBeautyPreviewProductJni.so'
    new = '/system_ext/lib64/libApsFaceBeautyPreviewProductJni.so'
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if old not in data:
            continue
        smali.write_text(data.replace(old, new), encoding='utf-8')
        return

    # COS 17 builds it from ApsUtils.getCameraAppLibDirectory(), which falls
    # back to /product/lib64 when the oplus camera APEX is absent.
    apsutils = next(Path(tmp_dir).glob(
        'smali*/com/oplus/ocs/camera/consumer/apsAdapter/adapter/ApsUtils.smali'), None)
    if apsutils is not None:
        data = apsutils.read_text(encoding='utf-8')
        start = data.find('.method public static getCameraAppLibDirectory()Ljava/lang/String;')
        end = data.find('.end method', start)
        old = '    const-string v0, "/product/lib64"\n'
        if start != -1 and data[start:end].count(old) == 1:
            method = data[start:end].replace(old, '    const-string v0, "/system_ext/lib64"\n')
            apsutils.write_text(data[:start] + method + data[end:], encoding='utf-8')
            return

    raise ValueError('com.oplus.camera.unit.sdk.jar ProductJni probe path not found')

def blob_fixup_apsclient_force_java_heif(ctx, file, file_path, *args, **kwargs):
    # OPlus supports two HEIF handoffs: optional native helpers when dlopen can
    # resolve them, otherwise its Java-reflection fallback. Stock keeps this APS
    # client in /product and the helpers in /system_ext, so product namespace
    # isolation selects reflection. Our system_ext remap co-located them and
    # unintentionally enabled the native route that stock CPH2747 does not use.
    path = Path(file_path)
    blob = path.read_bytes()
    actual_sha256 = sha256(blob).hexdigest()
    if actual_sha256 != APSCLIENT_STOCK_SHA256:
        raise ValueError(
            'APS client SHA-256 mismatch: '
            f'expected {APSCLIENT_STOCK_SHA256}, found {actual_sha256}'
        )

    patched = bytearray(blob)
    for offset, expected, replacement in APSCLIENT_HEIF_DLOPEN_TARGETS:
        end = offset + len(expected)
        if blob[offset:end] != expected:
            raise ValueError(
                f'APS client dlopen target mismatch at {offset:#x}: '
                f'expected {expected!r}, found {blob[offset:end]!r}'
            )
        patched[offset:end] = replacement

    result = bytes(patched)
    patched_sha256 = sha256(result).hexdigest()
    if patched_sha256 != APSCLIENT_PATCHED_SHA256:
        raise ValueError(
            'patched APS client SHA-256 mismatch: '
            f'expected {APSCLIENT_PATCHED_SHA256}, found {patched_sha256}'
        )
    path.write_bytes(result)


lib_fixups: lib_fixups_user_type = {
    # **lib_fixups already includes the clang RT ubsan and proto 3.9.1
    # fixups that were previously handled by the bash helper functions
    # lib_to_package_fixup_clang_rt_ubsan_standalone and
    # lib_to_package_fixup_proto_3_9_1 — no need to add them explicitly.
    **lib_fixups,
    (
        'libSuperTextWrapper',
        'libXDocProcessSDK',
        'libYTCommon',
        'libmpbase',
        'libextendfile',
    ): lib_fixup_system_ext_suffix,
}

# OnePlus Gallery (OppoGallery2), AIUnit and Private Safe (FileEncryption),
# from OxygenOS 17.0.1.200 (CPH2769_11.C.17). Helper classes live in smali/.

_OPPOGALLERY_SMALI = Path(__file__).resolve().parent / 'smali'


def _oppogallery_find_smali(tmp_dir, rel: str) -> Path:
    hits = list(Path(tmp_dir).glob(f'smali*/{rel}'))
    if len(hits) != 1:
        raise ValueError(f'{rel}: expected 1 smali file, found {len(hits)}')
    return hits[0]


def _oppogallery_add_helper(anchor: Path, anchor_rel: str, app: str, helper_rel: str):
    # Put the helper in the same smali dir (dex) as the class that calls it.
    dst = anchor.parents[len(anchor_rel.split('/')) - 1] / helper_rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_OPPOGALLERY_SMALI / app / helper_rel, dst)


def blob_fixup_oppogallery_unpack(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    run_cmd([java_path, '-Xmx16g', '-jar', apktool_path, 'd', file_path, '-o', tmp_dir, '-f'])


def blob_fixup_oppogallery_pack(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    run_cmd([java_path, '-Xmx16g', '-jar', apktool_path, 'b', tmp_dir, '-o', file_path])


def blob_fixup_oppogallery_receiver_flags(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # ColorOS lets its own apps register receivers without RECEIVER_EXPORTED
    # or RECEIVER_NOT_EXPORTED; AOSP throws. Clear EXPORTED (0x2) and set
    # NOT_EXPORTED (0x4) at the ActionReceiver registration.
    if tmp_dir is None:
        return

    smali = _oppogallery_find_smali(
        tmp_dir, 'com/oplus/gallery/foundation/uikit/broadcast/bus/ActionReceiver.smali')
    data = smali.read_text(encoding='utf-8')
    fixed, count = re.subn(
        r'(    iget (v\d+), v\d+, L[^;]+;->c:I\n)'
        r'(\n    move-object v3, p0\n(?:\n    \.line \d+\n)?'
        r'    invoke-virtual/range \{v\d+ \.\. \2\}, Landroid/content/Context;->registerReceiver\()',
        lambda m: f'{m[1]}\n    and-int/lit8 {m[2]}, {m[2]}, -0x3\n\n    or-int/lit8 {m[2]}, {m[2]}, 0x4\n{m[3]}',
        data,
    )
    if count != 1:
        raise ValueError(f'OppoGallery2 receiver flags: expected 1, patched {count}')
    smali.write_text(fixed, encoding='utf-8')


# Stock app features (my_region/etc/extension/com.oplus.app-features.xml).
# ColorOS serves them from a provider in oplus-services that isn't running
# here, so the gallery gets "" for its server URLs and the Text tab fonts,
# stickers and watermarks fail with "Expected URL scheme 'http' or 'https'".
_OPPOGALLERY_APP_FEATURE_STRINGS = {
    'com.oplus.gallery3d.videoeditor_url': 'https://fourier-videoclip-eu.allawnos.com',
    'com.oplus.gallery3d.rm_editor_url': 'https://rl-videoclip-fr.allawntech.com',
    'com.oplus.gallery3d.aihd_url': 'https://realme-ai-nl.allawntech.com/',
    'com.oplus.aipaint.area': 'EUEX',
}


def blob_fixup_oppogallery_app_feature_fallback(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    smali = _oppogallery_find_smali(tmp_dir, 'com/oplus/coreapp/appfeature/a.smali')
    data = smali.read_text(encoding='utf-8')
    sig = 'public static d(Landroid/content/ContentResolver;Ljava/lang/String;)Ljava/lang/String;'
    body = [
        '    .locals 2',
        '',
        '    const-string v0, "String"',
        '',
        '    invoke-static {p0, p1, v0}, Lcom/oplus/coreapp/appfeature/a;->e(Landroid/content/ContentResolver;Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;',
        '',
        '    move-result-object v0',
        '',
        '    if-eqz v0, :macan_fallback',
        '',
        '    invoke-virtual {v0}, Ljava/lang/String;->isEmpty()Z',
        '',
        '    move-result v1',
        '',
        '    if-nez v1, :macan_fallback',
        '',
        '    return-object v0',
        '',
        '    :macan_fallback',
    ]
    for i, (key, value) in enumerate(_OPPOGALLERY_APP_FEATURE_STRINGS.items()):
        body += [
            f'    const-string v0, "{key}"',
            '',
            '    invoke-virtual {v0, p1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z',
            '',
            '    move-result v1',
            '',
            f'    if-eqz v1, :macan_next_{i}',
            '',
            f'    const-string v0, "{value}"',
            '',
            '    return-object v0',
            '',
            f'    :macan_next_{i}',
        ]
    body += ['    const-string v0, ""', '', '    return-object v0', '']
    fixed = _replace_smali_method(data, sig, '\n'.join(body) + '\n')
    if fixed == data:
        raise ValueError('OppoGallery2 app feature getString not found')
    smali.write_text(fixed, encoding='utf-8')


def blob_fixup_oppogallery_manifest(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # oplus-fwk wrapper stubs, so Oplus framework classes resolve, and drop
    # undefined OEM permission gates that make components unreachable. Keep
    # com.oplus.permission.safe.*, which OplusSafePermissions declares. Let
    # the gallery see the system wallpaper picker for "Set as wallpaper"; its
    # queries only name the ColorOS one.
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    data = manifest.read_text(encoding='utf-8')
    sdk = '<uses-library android:name="com.oplus.camera.unit.sdk" android:required="false"/>'
    if 'oplus.camera.stubs' not in data:
        if sdk not in data:
            raise ValueError('OppoGallery2 camera unit sdk uses-library not found')
        data = data.replace(
            sdk, '<uses-library android:name="oplus.camera.stubs" android:required="false"/>\n        ' + sdk, 1)
    queries = '<queries>'
    if 'android.service.wallpaper.CROP_AND_SET_WALLPAPER' not in data:
        if data.count(queries) != 1:
            raise ValueError('OppoGallery2 queries element not found')
        data = data.replace(queries, queries + (
            '\n        <intent>'
            '\n            <action android:name="android.service.wallpaper.CROP_AND_SET_WALLPAPER"/>'
            '\n            <data android:mimeType="image/*"/>'
            '\n        </intent>'), 1)
    data = re.sub(
        r'\s+android:permission="(?!com\.oplus\.permission\.safe\.)(?:oplus|oppo|com\.oplus|com\.oppo|com\.heytap)[^"]*"',
        '',
        data,
    )
    manifest.write_text(data, encoding='utf-8')


def blob_fixup_oppogallery_system_share_sheet(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # ShareHelper.i: the secure-container check (owh.m0) picks the Android
    # chooser over the gallery's own share page (privacy panel, Quick Share
    # card). Force that branch here only: PhotoMenuShareActionRule reads m0
    # too and would block sharing.
    if tmp_dir is None:
        return

    smali = _oppogallery_find_smali(tmp_dir, 'com/oplus/gallery/business_lib/helper/ShareHelper.smali')
    data = smali.read_text(encoding='utf-8')
    fixed, count = re.subn(
        r'(sget-object (\w+), Lcom/oplus/aiunit/vision/owh;->m0:Lkotlin/Lazy;\n'
        r'(?:.*\n){1,60}?\s*invoke-virtual \{\2\}, Ljava/lang/Boolean;->booleanValue\(\)Z\n'
        r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*move-result \2\n)',
        lambda m: m.group(1) + f'\n    const/4 {m.group(2)}, 0x1\n',
        data,
    )
    if count != 1:
        raise ValueError(f'OppoGallery2 ShareHelper container check: expected 1, patched {count}')
    smali.write_text(fixed, encoding='utf-8')


_OPPOGALLERY_GCLOUD_OFF = """
    const-string v0, "feature_is_support_google_cloud"

    invoke-virtual {v0, p1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :macan_no_gcloud

    const-string v0, "feature_is_support_google_cloud_local"

    invoke-virtual {v0, p1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :macan_gcloud_next

    :macan_no_gcloud
    sget-object v0, Ljava/lang/Boolean;->FALSE:Ljava/lang/Boolean;

    return-object v0

    :macan_gcloud_next
"""


def blob_fixup_oppogallery_no_google_cloud(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Google Photos backup ("not installed" banner, "Restore from Google
    # Photos", Settings > Backup): report the features as unsupported.
    if tmp_dir is None:
        return

    smali = _oppogallery_find_smali(
        tmp_dir, 'com/oplus/gallery/framework/abilities/config/storage/OtherSystemStorage.smali')
    data = smali.read_text(encoding='utf-8')
    head = ('.method public final h(Lcom/oplus/aiunit/vision/ixa;Z)Ljava/lang/Boolean;\n'
            '    .locals 8\n')
    start = data.find(head)
    end = data.find('move-result-object p1\n', start) if start >= 0 else -1
    if end < 0 or 'feature_is_support_google_cloud_local' not in data:
        raise ValueError('OppoGallery2 OtherSystemStorage.h not found')
    end += len('move-result-object p1\n')
    smali.write_text(data[:end] + _OPPOGALLERY_GCLOUD_OFF + data[end:], encoding='utf-8')


def _oppogallery_patch_settings_xml(tmp_dir, fn):
    xml = Path(tmp_dir) / 'res/xml/setting_album_settings.xml'
    xml.write_text(fn(xml.read_text(encoding='utf-8')), encoding='utf-8')


def blob_fixup_oppogallery_hide_share_settings(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Settings > Sharing (remove personal information, compatible formats)
    # only applies to the gallery's own share page, gone with the chooser.
    if tmp_dir is None:
        return

    def fix(data):
        old = 'android:key="pref_category_key_sending">'
        if data.count(old) != 1:
            raise ValueError('OppoGallery2 pref_category_key_sending not found')
        return data.replace(old, 'android:key="pref_category_key_sending" app:isPreferenceVisible="false">')

    _oppogallery_patch_settings_xml(tmp_dir, fix)


def blob_fixup_oppogallery_settings_prefs_visible(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # "Show Locked album" and "Label AI content" start hidden and onResume
    # shows them after the first layout, so they animate in and the rows
    # below jump. Start them visible; onResume still hides unsupported ones.
    if tmp_dir is None:
        return

    def fix(data):
        for key in ('pref_key_safe_box_album', 'pref_key_AI_logo'):
            data, count = re.subn(
                r'(<[^<>]*android:key="' + key + r'"[^<>]*app:isPreferenceVisible=")false(")',
                r'\1true\2',
                data,
            )
            if count != 1:
                raise ValueError(f'OppoGallery2 hidden preference {key} not found')
        return data

    _oppogallery_patch_settings_xml(tmp_dir, fix)


def blob_fixup_oppogallery_share_preview(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Share the real file through the gallery's FileProvider: the gallery's
    # item id isn't the MediaStore _id here, so its content://media URIs
    # point at the wrong rows. Also put EXTRA_STREAM into ClipData so the
    # chooser shows a preview and forwards the read grant. See ShareClip.
    if tmp_dir is None:
        return

    rel = 'com/oplus/gallery/business_lib/helper/ShareHelper$showShareDialog$2.smali'
    smali = _oppogallery_find_smali(tmp_dir, rel)
    _oppogallery_add_helper(smali, rel, 'OppoGallery2', 'com/macan/gallery/ShareClip.smali')
    data = smali.read_text(encoding='utf-8')
    fixed, count = re.subn(
        r'invoke-static \{(\w+), (\w+)\}, Landroid/content/Intent;->createChooser'
        r'\(Landroid/content/Intent;Ljava/lang/CharSequence;\)Landroid/content/Intent;'
        r'(?=\n(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*move-result-object \1\n'
        r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*invoke-virtual \{(\w+), \1\}, Landroid/content/Context;->startActivity)',
        r'invoke-static {\3, \1}, Lcom/macan/gallery/ShareClip;->addClipData(Landroid/content/Context;Landroid/content/Intent;)Landroid/content/Intent;'
        '\n\n    move-result-object \\1\n\n    '
        r'invoke-static {\1, \2}, Landroid/content/Intent;->createChooser(Landroid/content/Intent;Ljava/lang/CharSequence;)Landroid/content/Intent;',
        data,
    )
    if count != 1:
        raise ValueError(f'OppoGallery2 showShareDialog createChooser: expected 1, patched {count}')
    smali.write_text(fixed, encoding='utf-8')

    smali = _oppogallery_find_smali(tmp_dir, 'com/oplus/gallery/business_lib/helper/ShareHelper.smali')
    data = smali.read_text(encoding='utf-8')
    head = '.method public static c(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;\n    .locals 3\n'
    if data.count(head) != 1:
        raise ValueError('OppoGallery2 ShareHelper.c not found')
    smali.write_text(data.replace(head, head + """
    invoke-static {p0}, Lcom/macan/gallery/ShareClip;->uriForItem(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;

    move-result-object v0

    if-eqz v0, :macan_share_orig

    return-object v0

    :macan_share_orig
"""), encoding='utf-8')


def blob_fixup_oppogallery_set_as_wallpaper(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # "Set as wallpaper" went straight to one cropper with a wrong media URI.
    # Give the system wallpaper picker the real file instead. See SetAs.
    if tmp_dir is None:
        return

    rel = 'com/oplus/aiunit/vision/z550.smali'
    smali = _oppogallery_find_smali(tmp_dir, rel)
    data = smali.read_text(encoding='utf-8')
    if '.source "SetWallpaperOperation.kt"' not in data:
        raise ValueError('OppoGallery2 z550 is not SetWallpaperOperation')
    _oppogallery_add_helper(smali, rel, 'OppoGallery2', 'com/macan/gallery/SetAs.smali')
    for old, new in (
        ('invoke-static {v6}, Lcom/oplus/aiunit/vision/fyb;->c(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;',
         'invoke-static {v6}, Lcom/macan/gallery/SetAs;->uriFor(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;'),
        ('invoke-interface {v2, v0, v5, v3}, Lcom/oplus/gallery/business_lib/api/IPictureEditorDM;->a(Landroid/app/Activity;Landroid/net/Uri;Z)V',
         'invoke-static {v0, v5, v3}, Lcom/macan/gallery/SetAs;->start(Landroid/app/Activity;Landroid/net/Uri;Z)V'),
    ):
        if data.count(old) != 1:
            raise ValueError(f'OppoGallery2 SetWallpaperOperation anchor not found: {old[:60]}')
        data = data.replace(old, new)
    smali.write_text(data, encoding='utf-8')


def blob_fixup_oppogallery_first_api_level(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # The build caps ro.product.first_api_level at 32, and the gallery
    # hides the AI editors (deblur, reflection removal, clarity,
    # composition) below 35. Read ro.oplus.first_api_level, which
    # opluscamera.mk sets to the real shipping level, instead: in code,
    # and in the string resource behind the first_api_level config key.
    if tmp_dir is None:
        return

    old, new = '"ro.product.first_api_level"', '"ro.oplus.first_api_level"'
    count = 0
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if old in data:
            count += data.count(old)
            smali.write_text(data.replace(old, new), encoding='utf-8')
    if count == 0:
        raise ValueError('OppoGallery2 first_api_level reads not found')

    strings = Path(tmp_dir) / 'res/values/strings.xml'
    data = strings.read_text(encoding='utf-8')
    old = '<string name="property_ro_product_first_api_level">ro.product.first_api_level</string>'
    new = '<string name="property_ro_product_first_api_level">ro.oplus.first_api_level</string>'
    if data.count(old) != 1:
        raise ValueError('OppoGallery2 first_api_level string resource not found')
    strings.write_text(data.replace(old, new), encoding='utf-8')


def blob_fixup_aiunit_settings_category(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # The "AI Service Engine" Settings tile only has the Oplus-only
    # com.android.settings.category.export key, so AOSP Settings files it
    # under no category and shows it on unrelated pages (Android version).
    # Put it in Security & privacy > More security.
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    data = manifest.read_text(encoding='utf-8')
    old = ('<meta-data android:name="com.android.settings.category.export" '
           'android:value="com.oplus.settings.category.ia.strengthen_service"/>')
    new = ('<meta-data android:name="com.android.settings.category" '
           'android:value="com.android.settings.category.ia.advanced_security"/>')
    if data.count(old) != 1:
        raise ValueError('AIUnit Settings category metadata not found')
    manifest.write_text(data.replace(old, new), encoding='utf-8')


def blob_fixup_fileencryption_device_credential(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Private Safe's password is ColorOS Settings' privacy password, which
    # doesn't exist here. Use the device screen lock (pattern, PIN, password,
    # biometrics) instead, skip the My Files gate before "Set as public", map
    # the face/fingerprint enroll buttons and the password setting to AOSP
    # Settings. See PrivacyLock.
    if tmp_dir is None:
        return

    root = Path(tmp_dir)
    dst = root / 'smali/com/macan/privatesafe/PrivacyLock.smali'
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_OPPOGALLERY_SMALI / 'FileEncryption/com/macan/privatesafe/PrivacyLock.smali', dst)

    g0 = root / 'smali/com/oplus/encryption/common/utils/g0.smali'
    data = g0.read_text(encoding='utf-8')
    sig = 'public static final a(Landroid/content/Context;)Z'
    fixed = _replace_smali_method(
        data,
        sig,
        '    .locals 1\n\n'
        '    invoke-static {p0}, Lcom/macan/privatesafe/PrivacyLock;->isSecure(Landroid/content/Context;)Z\n\n'
        '    move-result v0\n\n'
        '    return v0\n',
    )
    if fixed == data or 'PrivacyStateProvider' not in data:
        raise ValueError('FileEncryption password check (g0.a) not found')
    g0.write_text(fixed, encoding='utf-8')

    act = root / 'smali/com/oplus/encryption/main/activity/FileSafeActivity.smali'
    data = act.read_text(encoding='utf-8')
    fixed, count = re.subn(
        r'invoke-virtual \{(\w+), (\w+), (\w+)\}, Landroidx/activity/ComponentActivity;->startActivityForResult\(Landroid/content/Intent;I\)V',
        r'invoke-static {\1, \2, \3}, Lcom/macan/privatesafe/PrivacyLock;->startForResult(Landroid/app/Activity;Landroid/content/Intent;I)V',
        data,
    )
    if 'PRIVACY_PWD_CONFIRM' not in data or 'ChooseGenericPrivacy' not in data or count < 2:
        raise ValueError(f'FileEncryption FileSafeActivity password launches not found ({count})')
    act.write_text(fixed, encoding='utf-8')

    gate = re.compile(
        r'(const-string (\w+), "com\.oneplus\.filemanager"\n(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*)'
        r'invoke-static \{(\w+), \2\}, Lcom/oplus/encryption/common/utils/b0;->[ab]'
        r'\(Landroid/content/Context;Ljava/lang/String;\)Z'
    )
    hits = 0
    for smali in (root / 'smali').rglob('*.smali'):
        data = smali.read_text(encoding='utf-8')
        if 'com.oneplus.filemanager' not in data:
            continue
        fixed, count = gate.subn(
            r'\1invoke-static {\3, \2}, Lcom/macan/privatesafe/PrivacyLock;'
            r'->fileManagerGate(Landroid/content/Context;Ljava/lang/String;)Z',
            data,
        )
        if count:
            smali.write_text(fixed, encoding='utf-8')
            hits += count
    if hits != 8:
        raise ValueError(f'FileEncryption My Files gate: expected 8, patched {hits}')

    for name in ('n', 'm'):
        smali = root / f'smali/com/oplus/encryption/settings/{name}.smali'
        data = smali.read_text(encoding='utf-8')
        fixed, count = re.subn(
            r'invoke-virtual \{(\w+), (\w+), (\w+)\}, Landroidx/fragment/app/Fragment;'
            r'->startActivityForResult\(Landroid/content/Intent;I\)V',
            r'invoke-static {\1, \2, \3}, Lcom/macan/privatesafe/PrivacyLock;'
            r'->startFromFragment(Landroidx/fragment/app/Fragment;Landroid/content/Intent;I)V',
            data,
        )
        if count == 0 or 'oplus.intent.action.settings.' not in data:
            raise ValueError(f'FileEncryption settings/{name}.smali biometric launch not found')
        smali.write_text(fixed, encoding='utf-8')

    smali = root / 'smali/com/oplus/encryption/settings/EncryptionSettingsFragment.smali'
    data = smali.read_text(encoding='utf-8')
    old = '"oplus.intent.action.settings.PRIVACY_PWD_SETTINGS"'
    if data.count(old) != 1:
        raise ValueError('FileEncryption PRIVACY_PWD_SETTINGS launch not found')
    smali.write_text(data.replace(old, '"android.app.action.SET_NEW_PASSWORD"'), encoding='utf-8')


def blob_fixup_fileencryption_secure_settings(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    if tmp_dir is None:
        return

    manifest = Path(tmp_dir) / 'AndroidManifest.xml'
    data = manifest.read_text(encoding='utf-8')
    perm = '<uses-permission android:name="android.permission.WRITE_SECURE_SETTINGS"/>'
    if perm not in data:
        manifest.write_text(data.replace('<application ', perm + '\n    <application ', 1), encoding='utf-8')


def blob_fixup_split_20m(ctx, file, file_path, *args, **kwargs):
    # Over GitHub's 100 MB file limit: split after fixups, vendorsetup.sh joins.
    for part in glob.glob(f'{file_path}.part*'):
        Path(part).unlink()
    run_cmd(['split', '--bytes=20M', '-d', file_path, f'{file_path}.part'])


blob_fixups: blob_fixups_user_type = {
    'system_ext/lib64/libAPSClient-cmd-jni.so': blob_fixup()
        .call(blob_fixup_apsclient_force_java_heif),
    # Match the camera provider and device interface versions that
    # libcameraservice uses, or Soong sees both V3 and V4.
    'system_ext/lib64/libcsextimpl.so': blob_fixup()
        .replace_needed('android.hardware.camera.provider-V3-ndk.so', 'android.hardware.camera.provider-V4-ndk.so')
        .replace_needed('android.hardware.camera.device-V3-ndk.so', 'android.hardware.camera.device-V4-ndk.so'),
    'system_ext/framework/com.oplus.camera.unit.sdk.jar': blob_fixup()
        .apktool_unpack('patches-sdk')
        .patch_dir('patches-sdk')
        .call(blob_fixup_camera_unit_facebeauty_probe_path)
        .apktool_pack()
        .stripzip(),
    'system_ext/priv-app/OplusCamera/OplusCamera.apk': blob_fixup()
        .call(blob_fixup_apktool_unpack_full)
        .call(blob_fixup_opluscamera_font)
        .call(blob_fixup_opluscamera_blur_seginit_guard)
        .call(blob_fixup_opluscamera_third_party_gallery)
        .call(blob_fixup_opluscamera_final_photo_preview)
        .call(blob_fixup_opluscamera_qr_mlkit)
        .call(blob_fixup_opluscamera_aac_stereo)
        .call(blob_fixup_opluscamera_settings_watermark)
        .call(blob_fixup_strip_oem_permissions)
        .apktool_pack()
        .stripzip()
        .call(blob_fixup_split_20m, need_tmp_dir=False),
    'system_ext/priv-app/OppoGallery2/OppoGallery2.apk': blob_fixup()
        .call(blob_fixup_oppogallery_unpack)
        .call(blob_fixup_oppogallery_receiver_flags)
        .call(blob_fixup_oppogallery_app_feature_fallback)
        .call(blob_fixup_oppogallery_manifest)
        .call(blob_fixup_oppogallery_system_share_sheet)
        .call(blob_fixup_oppogallery_no_google_cloud)
        .call(blob_fixup_oppogallery_hide_share_settings)
        .call(blob_fixup_oppogallery_settings_prefs_visible)
        .call(blob_fixup_oppogallery_share_preview)
        .call(blob_fixup_oppogallery_set_as_wallpaper)
        .call(blob_fixup_oppogallery_first_api_level)
        .call(blob_fixup_oppogallery_pack)
        .stripzip()
        .call(blob_fixup_split_20m, need_tmp_dir=False),
    'system_ext/priv-app/AIUnit/AIUnit.apk': blob_fixup()
        .call(blob_fixup_apktool_unpack_manifest)
        .call(blob_fixup_aiunit_settings_category)
        .apktool_pack()
        .stripzip(),
    'system_ext/priv-app/FileEncryption/FileEncryption.apk': blob_fixup()
        .call(blob_fixup_apktool_unpack_full)
        .call(blob_fixup_fileencryption_device_credential)
        .call(blob_fixup_fileencryption_secure_settings)
        .apktool_pack()
        .stripzip(),
}  # fmt: skip

namespace_imports = [
    'vendor/oneplus/macan',
    'vendor/oneplus/sm8850-common',
    'hardware/oplus',
]

module = ExtractUtilsModule(
    'macan-camera',
    'oneplus',
    device_rel_path='device/oneplus/macan-camera',
    blob_fixups=blob_fixups,
    lib_fixups=lib_fixups,
    namespace_imports=namespace_imports,
)

if __name__ == '__main__':
    utils = ExtractUtils.device(module)
    utils.run()
    
from pathlib import Path
import os
import re

CUSTOM_SOONG_BEGIN = "// BEGIN macan-camera CUSTOM SOONG MODULES"
CUSTOM_SOONG_END = "// END macan-camera CUSTOM SOONG MODULES"

def write_custom_android_bp():
    top = Path(os.environ.get(
        "ANDROID_BUILD_TOP",
        Path(__file__).resolve().parents[3],
    ))

    android_bp = top / "vendor" / "oneplus" / "macan-camera" / "Android.bp"
    if not android_bp.exists():
        return

    custom_block = f"""
{CUSTOM_SOONG_BEGIN}

dex_import {{
    name: "oplus-services",
    jars: ["proprietary/system/framework/oplus-services.jar"],
    system_ext_specific: false,
}}

{CUSTOM_SOONG_END}
"""
    old_text = android_bp.read_text()
    new_text = re.sub(
        rf"\n?{re.escape(CUSTOM_SOONG_BEGIN)}.*?{re.escape(CUSTOM_SOONG_END)}\n?",
        "",
        old_text,
        flags=re.S,
    ).rstrip() + "\n" + custom_block

    if new_text != old_text:
        android_bp.write_text(new_text)

write_custom_android_bp()
