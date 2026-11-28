export UNSAFE_DISABLE_HIDDENAPI_FLAGS=true

OPLUS_CAM="vendor/oneplus/macan-camera/proprietary/system_ext/priv-app/OplusCamera/OplusCamera.apk"
if [ ! -f "$OPLUS_CAM" ] || [ "${OPLUS_CAM}.part00" -nt "$OPLUS_CAM" ]; then
    cat "${OPLUS_CAM}".part* > "$OPLUS_CAM"
fi
