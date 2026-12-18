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


def _replace_smali_method(data: str, signature: str, body: str) -> str:
    return re.sub(
        rf'(?ms)^\.method {re.escape(signature)}\n.*?^\.end method',
        f'.method {signature}\n{body}.end method',
        data,
    )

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

def blob_fixup_opluscamera_hide_quick_launch(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # "Quick launch" (double press a volume key with the screen off) only
    # saves a secure setting that ColorOS's window manager acts on, so the
    # switch does nothing here. Remove it from the settings screen the way
    # the app does when the feature isn't supported. Double press power
    # still opens the camera.
    if tmp_dir is None:
        return

    gap = r'(?:\s*\.line \d+)*\s*'
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if ('.source "CameraSettingActivityFragment.java"' not in data
                or '"pref_camera_quick_launch_key"' not in data):
            continue
        pref = re.search(
            r'const-string (v\d+), "pref_camera_quick_launch_key"' + gap +
            r'invoke-virtual \{[vp]\d+, \1\}, L[^;]+;->\w+\(Ljava/lang/CharSequence;\)Landroidx/preference/Preference;' + gap +
            r'move-result-object (v\d+)' + gap +
            r'check-cast \2, Lcom/oplus/camera/ui/menu/CameraSwitchPreference;' + gap +
            r'iput-object \2, [vp]\d+, (L[^;]+;)->(\w+):Lcom/oplus/camera/ui/menu/CameraSwitchPreference;',
            data)
        if pref is None:
            raise ValueError('OplusCamera quick launch preference not found')
        cls, field = re.escape(pref[3]), re.escape(pref[4])
        fixed, count = re.subn(
            r'iget-boolean (v\d+), p0, ' + cls + r'->\w+:Z(' + gap +
            r'if-nez \1, :cond_\w+' + gap +
            r'iget-object v\d+, p0, ' + cls + '->' + field +
            r':Lcom/oplus/camera/ui/menu/CameraSwitchPreference;)',
            r'const/4 \1, 0x0\2', data)
        if count != 1:
            raise ValueError(f'OplusCamera quick launch removal: expected 1, patched {count}')
        smali.write_text(fixed, encoding='utf-8')
        return
    raise ValueError('OplusCamera CameraSettingActivityFragment not found')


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
# from OxygenOS 17.0.2.300 (CPH2769_11.C.18). Helper classes live in smali/.

_OPPOGALLERY_SMALI = Path(__file__).resolve().parent / 'smali'

# Gallery classes the helpers in smali/ refer to, by their OxygenOS 17.0.1.200
# names. R8 renames them between releases; _oppogallery_classes() finds the
# current names and _oppogallery_add_helper() rewrites the helpers.
_OPPOGALLERY_HELPER_CLASSES = {
    'path': 'Lcom/oplus/aiunit/vision/zrv;',
    'media_item': 'Lcom/oplus/aiunit/vision/fbq;',
    'context_getter': 'Lcom/oplus/aiunit/vision/e5b;',
    'data_manager': 'Lcom/oplus/aiunit/vision/fyb;',
}


def _oppogallery_find_smali(tmp_dir, rel: str) -> Path:
    hits = list(Path(tmp_dir).glob(f'smali*/{rel}'))
    if len(hits) != 1:
        raise ValueError(f'{rel}: expected 1 smali file, found {len(hits)}')
    return hits[0]


_oppogallery_source_index = {}


def _oppogallery_find_class(tmp_dir, source: str, *needles: str, super_class=None) -> Path:
    # R8 renames the gallery's classes between releases but keeps their
    # .source names. Find the one class from that source file that contains
    # all needles (strings or compiled patterns).
    key = str(tmp_dir)
    index = _oppogallery_source_index.get(key)
    if index is None:
        index = {}
        for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
            with open(smali, encoding='utf-8', errors='ignore') as f:
                for _ in range(4):
                    line = f.readline()
                    if line.startswith('.source "'):
                        index.setdefault(line[9:line.rindex('"')], []).append(smali)
                        break
        _oppogallery_source_index[key] = index
    hits = []
    for smali in index.get(source, []):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if super_class and f'\n.super {super_class}\n' not in data:
            continue
        if all(n.search(data) if isinstance(n, re.Pattern) else n in data for n in needles):
            hits.append(smali)
    if len(hits) != 1:
        raise ValueError(f'OppoGallery2 {source}: expected 1 matching class, found {len(hits)}')
    return hits[0]


def _oppogallery_descriptor(smali: Path) -> str:
    root = next(d for d in smali.parents if d.name.startswith('smali'))
    return 'L' + smali.relative_to(root).with_suffix('').as_posix() + ';'


def _oppogallery_classes(tmp_dir) -> dict:
    mo = 'Lcom/oplus/gallery/business_lib/model/data/base/MediaObject;'
    path = _oppogallery_descriptor(_oppogallery_find_class(
        tmp_dir, 'Path.java', f'.method public final f(){mo}\n'))
    return {
        'path': path,
        'media_item': _oppogallery_descriptor(_oppogallery_find_class(
            tmp_dir, 'MediaItem.java', '.method public A()Ljava/lang/String;\n', super_class=mo)),
        'context_getter': _oppogallery_descriptor(_oppogallery_find_class(
            tmp_dir, 'ContextGetter.kt', '.method public static a()Landroid/content/Context;\n')),
        'data_manager': _oppogallery_descriptor(_oppogallery_find_class(
            tmp_dir, 'DataManager.kt', f'.method public static final c({path})Landroid/net/Uri;\n')),
    }


def _oppogallery_add_helper(anchor: Path, anchor_rel: str, app: str, helper_rel: str, classes=None):
    # Put the helpers in a dex of their own: the gallery's dexes are close to
    # the 64K reference limit (17.31's classes16 overflows with ShareClip).
    root = anchor.parents[len(anchor_rel.split('/'))]
    helper_dex = next((d for d in root.glob('smali*') if (d / 'com/macan/gallery').is_dir()), None)
    if helper_dex is None:
        numbers = [1 if d.name == 'smali' else int(d.name[len('smali_classes'):])
                   for d in root.glob('smali*')
                   if d.name == 'smali' or d.name[len('smali_classes'):].isdigit()]
        helper_dex = root / f'smali_classes{max(numbers) + 1}'
    dst = helper_dex / helper_rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = (_OPPOGALLERY_SMALI / app / helper_rel).read_text(encoding='utf-8')
    for name, old in _OPPOGALLERY_HELPER_CLASSES.items():
        if classes and old in data:
            data = data.replace(old, classes[name])
    dst.write_text(data, encoding='utf-8')


def _oppogallery_rel(smali: Path) -> str:
    root = next(d for d in smali.parents if d.name.startswith('smali'))
    return smali.relative_to(root).as_posix()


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

    # The share entry point taking a Set of paths; the check is the first
    # Lazy<Boolean> after its "feature is disabled" guard.
    head = re.compile(r'(?m)^\.method public static final \w+\(Lcom/oplus/gallery/basebiz/uikit/activity/'
                      r'BaseActivity;Landroid/os/Bundle;L[^;]+;ILjava/util/Set;Lkotlin/jvm/functions/Function1;'
                      r'Lcom/oplus/gallery/business_lib/menuoperation/track/TrackCallerEntry;\)V\n')
    smali = _oppogallery_find_class(tmp_dir, 'ShareHelper.kt', head, '"key-media-path"')
    data = smali.read_text(encoding='utf-8')
    start = head.search(data).start()
    end = data.index('\n.end method', start)
    method, count = re.subn(
        r'(R\$string;->base_feature_is_disabled_tip:I\n(?:.*\n){1,12}?[ \t]*return-void\n'
        r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*:cond_\w+\n(?:[ \t]*(?:\.line \d+)?\n)*?'
        r'[ \t]*sget-object (\w+), L[^;]+;->\w+:Lkotlin/Lazy;\n'
        r'(?:.*\n){1,20}?\s*invoke-virtual \{\2\}, Ljava/lang/Boolean;->booleanValue\(\)Z\n'
        r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*move-result \2\n)',
        lambda m: m.group(1) + f'\n    const/4 {m.group(2)}, 0x1\n',
        data[start:end],
    )
    if count != 1:
        raise ValueError(f'OppoGallery2 ShareHelper container check: expected 1, patched {count}')
    smali.write_text(data[:start] + method + data[end:], encoding='utf-8')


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

    # The Boolean config lookup: p1 is a config key object, a() its name.
    head = re.compile(r'\.method public final \w+\((L[^;]+;)Z\)Ljava/lang/Boolean;\n    \.locals 8\n'
                      r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*invoke-virtual \{p1\}, \1->a\(\)Ljava/lang/String;\n'
                      r'(?:[ \t]*(?:\.line \d+)?\n)*?[ \t]*move-result-object p1\n')
    smali = _oppogallery_find_class(
        tmp_dir, 'OtherSystemStorage.kt', head, '"feature_is_support_google_cloud_local"')
    data = smali.read_text(encoding='utf-8')
    matches = list(head.finditer(data))
    if len(matches) != 1:
        raise ValueError(f'OppoGallery2 OtherSystemStorage Boolean lookup: expected 1, found {len(matches)}')
    end = matches[0].end()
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

    classes = _oppogallery_classes(tmp_dir)
    path = classes['path']
    # The showShareDialog lambda that starts the system chooser.
    smali = _oppogallery_find_class(
        tmp_dir, 'ShareHelper.kt', 'Landroid/content/Intent;->createChooser(', 'Landroid/content/Context;->startActivity(')
    _oppogallery_add_helper(smali, _oppogallery_rel(smali), 'OppoGallery2', 'com/macan/gallery/ShareClip.smali', classes)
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

    # ShareHelper's Path -> content://media URI builder.
    head = re.compile(r'\.method public static \w+\(' + re.escape(path) + r'\)Landroid/net/Uri;\n    \.locals [1-9]\d*\n')
    smali = _oppogallery_find_class(tmp_dir, 'ShareHelper.kt', head, '"key-media-path"')
    data = smali.read_text(encoding='utf-8')
    matches = list(head.finditer(data))
    if len(matches) != 1:
        raise ValueError(f'OppoGallery2 ShareHelper Path URI builder: expected 1, found {len(matches)}')
    end = matches[0].end()
    smali.write_text(data[:end] + f"""
    invoke-static {{p0}}, Lcom/macan/gallery/ShareClip;->uriForItem({path})Landroid/net/Uri;

    move-result-object v0

    if-eqz v0, :macan_share_orig

    return-object v0

    :macan_share_orig
""" + data[end:], encoding='utf-8')


def blob_fixup_oppogallery_set_as_wallpaper(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # "Set as wallpaper" went straight to one cropper with a wrong media URI.
    # Give the system wallpaper picker the real file instead. See SetAs.
    if tmp_dir is None:
        return

    classes = _oppogallery_classes(tmp_dir)
    path, data_manager = classes['path'], classes['data_manager']
    smali = _oppogallery_find_class(
        tmp_dir, 'SetWallpaperOperation.kt',
        'Lcom/oplus/gallery/business_lib/api/IPictureEditorDM;->a(Landroid/app/Activity;Landroid/net/Uri;Z)V')
    _oppogallery_add_helper(smali, _oppogallery_rel(smali), 'OppoGallery2', 'com/macan/gallery/SetAs.smali', classes)
    data = smali.read_text(encoding='utf-8')
    for old, new in (
        (r'invoke-static \{(\w+)\}, ' + re.escape(f'{data_manager}->c({path})Landroid/net/Uri;'),
         rf'invoke-static {{\1}}, Lcom/macan/gallery/SetAs;->uriFor({path})Landroid/net/Uri;'),
        (r'invoke-interface \{\w+, (\w+), (\w+), (\w+)\}, Lcom/oplus/gallery/business_lib/api/IPictureEditorDM;'
         r'->a\(Landroid/app/Activity;Landroid/net/Uri;Z\)V',
         r'invoke-static {\1, \2, \3}, Lcom/macan/gallery/SetAs;->start(Landroid/app/Activity;Landroid/net/Uri;Z)V'),
    ):
        data, count = re.subn(old, new, data)
        if count != 1:
            raise ValueError(f'OppoGallery2 SetWallpaperOperation anchor: expected 1, patched {count}: {old[:60]}')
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


# ColorOS version the gallery gets: COS 16 (ro.build.version.oplus.api 38,
# sub_api 47), as on the build the gallery was taken from.
_OPPOGALLERY_OPLUS_API = 38
_OPPOGALLERY_OPLUS_SUB_API = 47


def blob_fixup_oppogallery_cos16_version(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # opluscamera.mk reports ColorOS 17 (oplus.api 40) for the COS 17
    # camera. From 40 on, the gallery's COUI views switch to the COS 17
    # material blur effects, which this ROM doesn't render the ColorOS way:
    # the AI editing page in Create stops scrolling and the photo picker
    # stutters. Give the gallery's own version checks the COS 16 values;
    # the version strings sent to OPPO's servers are left alone.
    if tmp_dir is None:
        return

    patterns = [
        (re.compile(r'sget ([vp]\d+), Lcom/oplus/os/OplusBuild\$VERSION;->SDK_VERSION:I'),
         rf'const/16 \1, {_OPPOGALLERY_OPLUS_API:#x}'),
        (re.compile(r'sget ([vp]\d+), Lcom/oplus/os/OplusBuild\$VERSION;->SDK_SUB_VERSION:I'),
         rf'const/16 \1, {_OPPOGALLERY_OPLUS_SUB_API:#x}'),
        (re.compile(r'invoke-static \{\}, Lcom/oplus/os/OplusBuild;->getOplusOSVERSION\(\)I'
                    r'((?:\s+\.line \d+)*)\s+move-result ([vp]\d+)'),
         rf'const/16 \2, {_OPPOGALLERY_OPLUS_API:#x}\1'),
    ]
    counts = [0] * len(patterns)
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if 'Lcom/oplus/os/OplusBuild' not in data:
            continue
        new = data
        for i, (pattern, repl) in enumerate(patterns):
            new, n = pattern.subn(repl, new)
            counts[i] += n
        if new != data:
            smali.write_text(new, encoding='utf-8')
    if counts != [25, 10, 14]:
        raise ValueError(f'OppoGallery2 ColorOS version reads changed: {counts}')


def blob_fixup_oppogallery_no_video_wallpaper(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Setting a video as wallpaper needs the ColorOS wallpaper app
    # (com.oplus.wallpapers): without it the gallery waits on "Processing"
    # forever. Report video wallpaper as unsupported, which hides the
    # entry for videos; photos keep "Set as wallpaper".
    if tmp_dir is None:
        return

    hits = []
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if '.source "OtherSystemStorage.kt"' in data and '"com.oplus.wallpapers.video_wallpaper"' in data:
            hits.append((smali, data))
    if len(hits) != 1:
        raise ValueError(f'OppoGallery2 video wallpaper check not found ({len(hits)})')
    smali, data = hits[0]

    key = data.index('"com.oplus.wallpapers.video_wallpaper"')
    start = data.rindex('.method ', 0, key)
    end = data.index('.end method', key) + len('.end method')
    method = data[start:end]
    if not method.split('\n', 1)[0].endswith(')Z') or method.count('return p0') != 1:
        raise ValueError('OppoGallery2 video wallpaper check changed')
    method = method.replace('return p0', 'const/4 p0, 0x0\n\n    return p0')

    smali.write_text(data[:start] + method + data[end:], encoding='utf-8')


def blob_fixup_oppogallery_display_mode_size(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # The photo page asks for a frame rate through preferredDisplayModeId,
    # taking the first supported mode with that refresh rate. With a lower
    # Screen resolution that mode has the full resolution, so the screen
    # switches resolution on every photo open/close and the transitions
    # restart. Only offer modes with the current resolution. See DisplayModes.
    if tmp_dir is None:
        return

    call = 'invoke-virtual {v0}, Landroid/view/Display;->getSupportedModes()[Landroid/view/Display$Mode;'
    hits = []
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if '.source "HardwareScreenImpl.kt"' not in data or 'preferredDisplayModeId' not in data:
            continue
        for start in [i for i in range(len(data)) if data.startswith('.method ', i)]:
            end = data.index('.end method', start)
            method = data[start:end]
            if 'iput v0, v4, Landroid/view/WindowManager$LayoutParams;->preferredDisplayModeId:I' in method:
                hits.append((smali, data, start, end, method))
    if len(hits) != 1:
        raise ValueError(f'OppoGallery2 display mode request not found ({len(hits)})')
    smali, data, start, end, method = hits[0]
    if method.count(call) != 1:
        raise ValueError('OppoGallery2 display mode request changed')
    method = method.replace(
        call,
        'invoke-static {v0}, Lcom/macan/gallery/DisplayModes;->sameSizeModes(Landroid/view/Display;)[Landroid/view/Display$Mode;')
    smali.write_text(data[:start] + method + data[end:], encoding='utf-8')

    root = next(d for d in smali.parents if d.name.startswith('smali'))
    rel = smali.relative_to(root).as_posix()
    _oppogallery_add_helper(smali, rel, 'OppoGallery2', 'com/macan/gallery/DisplayModes.smali')


def blob_fixup_oppogallery_view_snapshot(ctx, file, file_path, *args, tmp_dir=None, **kwargs):
    # Opening a Create tab card (Slow-mo playback, ...) snapshots the card
    # for the transition by drawing it on a software Bitmap canvas, which
    # throws "Software rendering doesn't support hardware bitmaps" when the
    # card shows a hardware bitmap. Record the view into a Picture instead,
    # and let Android render the Picture on the GPU when it needs to.
    if tmp_dir is None:
        return

    sig = '.method public static g(Landroid/view/View;III)Landroid/graphics/Bitmap;'
    hits = []
    for smali in Path(tmp_dir).glob('smali*/**/*.smali'):
        data = smali.read_text(encoding='utf-8', errors='ignore')
        if '.source "ViewExt.kt"' in data and sig in data:
            hits.append((smali, data))
    if len(hits) != 1:
        raise ValueError(f'OppoGallery2 view snapshot helper not found ({len(hits)})')
    smali, data = hits[0]

    start = data.index(sig)
    end = data.index('.end method', start) + len('.end method')
    method = data[start:end]

    if method.count('    .locals 4\n') != 1:
        raise ValueError('OppoGallery2 view snapshot locals not found')
    method = method.replace('    .locals 4\n', '    .locals 6\n')

    lines = r'(?:\s*\.line \d+)*\s*'
    canvas = re.compile(
        r'(move-result-object v0' + lines + r')'
        r'invoke-static \{v0, v0\}, L[\w/$]+;->a\(Landroid/graphics/Bitmap;'
        r'Landroid/graphics/Bitmap;\)Landroid/graphics/Canvas;' + lines +
        r'move-result-object v2\n')
    method, count = canvas.subn(lambda m: m.group(1) + '''new-instance v4, Landroid/graphics/Picture;
    invoke-direct {v4}, Landroid/graphics/Picture;-><init>()V
    invoke-virtual {v0}, Landroid/graphics/Bitmap;->getWidth()I
    move-result v2
    invoke-virtual {v0}, Landroid/graphics/Bitmap;->getHeight()I
    move-result v3
    invoke-virtual {v4, v2, v3}, Landroid/graphics/Picture;->beginRecording(II)Landroid/graphics/Canvas;
    move-result-object v2
''', method)
    if count != 1:
        raise ValueError('OppoGallery2 view snapshot canvas not found')

    if method.count('return-object') != 1 or not re.search(r'return-object v0\s+\.end method$', method):
        raise ValueError('OppoGallery2 view snapshot return not found')
    method = re.sub(r'return-object v0(\s+\.end method)$', lambda m: '''invoke-virtual {v4}, Landroid/graphics/Picture;->endRecording()V
    invoke-virtual {v4}, Landroid/graphics/Picture;->requiresHardwareAcceleration()Z
    move-result v5
    if-eqz v5, :macan_software_snapshot
    invoke-virtual {v0}, Landroid/graphics/Bitmap;->getWidth()I
    move-result v2
    invoke-virtual {v0}, Landroid/graphics/Bitmap;->getHeight()I
    move-result v3
    invoke-virtual {v0}, Landroid/graphics/Bitmap;->recycle()V
    sget-object v1, Landroid/graphics/Bitmap$Config;->HARDWARE:Landroid/graphics/Bitmap$Config;
    invoke-static {v4, v2, v3, v1}, Landroid/graphics/Bitmap;->createBitmap(Landroid/graphics/Picture;IILandroid/graphics/Bitmap$Config;)Landroid/graphics/Bitmap;
    move-result-object v1
    sget-object v2, Landroid/graphics/Bitmap$Config;->ARGB_8888:Landroid/graphics/Bitmap$Config;
    const/4 v3, 0x1
    invoke-virtual {v1, v2, v3}, Landroid/graphics/Bitmap;->copy(Landroid/graphics/Bitmap$Config;Z)Landroid/graphics/Bitmap;
    move-result-object v0
    invoke-virtual {v1}, Landroid/graphics/Bitmap;->recycle()V
    return-object v0

    :macan_software_snapshot
    new-instance v1, Landroid/graphics/Canvas;
    invoke-direct {v1, v0}, Landroid/graphics/Canvas;-><init>(Landroid/graphics/Bitmap;)V
    invoke-virtual {v1, v4}, Landroid/graphics/Canvas;->drawPicture(Landroid/graphics/Picture;)V
    return-object v0''' + m.group(1), method)

    smali.write_text(data[:start] + method + data[end:], encoding='utf-8')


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
        .call(blob_fixup_opluscamera_qr_mlkit)
        .call(blob_fixup_opluscamera_aac_stereo)
        .call(blob_fixup_opluscamera_hide_quick_launch)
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
        .call(blob_fixup_oppogallery_view_snapshot)
        .call(blob_fixup_oppogallery_no_video_wallpaper)
        .call(blob_fixup_oppogallery_display_mode_size)
        .call(blob_fixup_oppogallery_cos16_version)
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
