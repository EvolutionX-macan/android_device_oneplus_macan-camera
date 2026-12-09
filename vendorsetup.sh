export UNSAFE_DISABLE_HIDDENAPI_FLAGS=true

# Join APKs split into 20M parts to stay under GitHub's 100 MB file limit.
for OPLUS_SPLIT_APK in \
    vendor/oneplus/macan-camera/proprietary/system_ext/priv-app/OplusCamera/OplusCamera.apk \
    vendor/oneplus/macan-camera/proprietary/system_ext/priv-app/OppoGallery2/OppoGallery2.apk; do
    if [ -f "${OPLUS_SPLIT_APK}.part00" ] && { [ ! -f "$OPLUS_SPLIT_APK" ] || [ "${OPLUS_SPLIT_APK}.part00" -nt "$OPLUS_SPLIT_APK" ]; }; then
        cat "${OPLUS_SPLIT_APK}".part* > "$OPLUS_SPLIT_APK"
    fi
done
unset OPLUS_SPLIT_APK
