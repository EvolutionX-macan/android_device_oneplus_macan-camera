# OPlus Camera source tree
OPLUS_CAMERA_PATH := device/oneplus/macan-camera

# Blob dependencies
PRODUCT_PACKAGES += \
    CameraThemedIcon \
    android.hardware.graphics.common-V3-ndk.vendor \
    oplus-services

PRODUCT_SYSTEM_SERVER_JARS += \
    oplus-services

# Permissions
PRODUCT_COPY_FILES += \
    $(OPLUS_CAMERA_PATH)/configs/init/init.oplus.camera_rus.rc:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/init/init.oplus.camera_rus.rc \
    $(OPLUS_CAMERA_PATH)/configs/extension/com.oplus.app-features.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/extension/com.oplus.app-features.xml \
    $(OPLUS_CAMERA_PATH)/configs/permissions/com.oplus.android-features.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/com.oplus.android-features.xml \
    $(OPLUS_CAMERA_PATH)/configs/permissions/oplus_google_lens_config.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/oplus_google_lens_config.xml \
    $(OPLUS_CAMERA_PATH)/configs/permissions/privapp-permissions-oplus.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/privapp-permissions-oplus.xml \
    $(OPLUS_CAMERA_PATH)/configs/permissions/privapp-permissions-opgallery.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/privapp-permissions-opgallery.xml \
    $(OPLUS_CAMERA_PATH)/configs/framework/androidx.camera.extensions.impl.jar:$(TARGET_COPY_OUT_SYSTEM_EXT)/framework/androidx.camera.extensions.impl.jar \
    $(OPLUS_CAMERA_PATH)/configs/sysconfig/aiunit.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/sysconfig/aiunit.xml \
    $(OPLUS_CAMERA_PATH)/configs/sysconfig/hiddenapi-package-oplus-whitelist.xml:$(TARGET_COPY_OUT_SYSTEM)/etc/sysconfig/hiddenapi-package-oplus-whitelist.xml

# OplusCamera buffer exchange helpers.
PRODUCT_PACKAGES += \
    libNativeWinBuffExchange_camera_app_lib \
    libHeifEncoderWrapper_camera_app_lib

# OnePlus Gallery, AIUnit and Private Safe
PRODUCT_PACKAGES += \
    GalleryThemedIcon \
    OplusSafePermissions \
    libQnnHtp_gallery_app_lib \
    libQnnHtpPrepare_gallery_app_lib \
    libQnnHtpV81CalculatorStub_gallery_app_lib \
    libQnnHtpV81Stub_gallery_app_lib \
    libQnnSaver_gallery_app_lib \
    libQnnSystem_gallery_app_lib \
    libaiunit_base_jni_aiunit_app_lib \
    libaiunit_framework_aiunit_app_lib \
    libaiunit_framework_jni_aiunit_app_lib \
    libaiunit_sdk_core_aiunit_app_lib \
    libc++_aiunit_app_lib \
    libc++_shared_aiunit_app_lib \
    libcore_tokenizers_aiunit_app_lib \
    libdatastore_shared_counter_aiunit_app_lib \
    libdmabufheap_aiunit_app_lib \
    libopencv_java4_aiunit_app_lib

# AIUnit sends ro.build.version.ota with its cloud requests. Unset, the AI
# editor's eraser and recompose get empty results. Use the stock build the
# gallery and AIUnit come from.
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.build.version.ota=CPH2769_11.C.18_1180_202612071313

# Properties
PRODUCT_PRODUCT_PROPERTIES += \
    persist.vendor.camera.privapp.list=com.oplus.camera,com.oneplus.gallery \
    persist.camera.override_enable=true \
    persist.camera.override_preview_hdr_support=false \
    persist.sys.feature.dolby_vision=1 \
    persist.sys.feature.dolby_vision_app=1 \
    persist.sys.feature.hdr_vision_app=1 \
    persist.sys.feature.localhdr_version=2 \
    persist.sys.feature.support.edrlistener=true \
    persist.sys.feature.uhdr.support=true \
    persist.sys.oplus.anim_level=1 \
    persist.sys.camera.private.log.enable=debug,pre,mp \
    ro.build.version.module.sub_api=1 \
    ro.build.version.oplus.api=40 \
    ro.build.version.oplus.sub_api=25 \
    ro.build.version.oplusrom=V17.0.0 \
    ro.build.version.oplusrom.display=17.0.2 \
    ro.build.version.oplusrom.confidential=V17.0.0 \
    ro.com.google.lens.oem_camera_package=com.oplus.camera \
    ro.com.google.lens.oem_image_package=com.oneplus.gallery,com.oplus.screenshot \
    ro.camerax.extensions.enabled=true \
    ro.oplus.fusionlight=true \
    ro.oplus.camera.defercap.support=1 \
    ro.oplus.system.gallery.name=com.oneplus.gallery \
    ro.oplus.system.camera.name=com.oplus.camera \
    ro.oplus.camera.defercap.all.quick.visible.support=1 \
    ro.oplus.camera.livephoto.support=1 \
    ro.camera.disableHeicUltraHDR=1 \
    ro.vendor.oplus.hdr.uniform=1 \
    ro.vendor.oplus.vendorxml.enable=1 \
    vendor.oplus.hdr.uniform.debug=1 \
    oplus.software.camera.10bit=1 \
    ro.camera.notify_nfc=1 \
    ro.oplus.camera.facing.front.need.disable.nfc=1 \
    ro.oplus.camera.portrait.center.switch=oplus.switch.portrait.center \
    ro.oplus.camera.portrait_center.prefix=oplus.portrait.center. \
    ro.oplus.camera.video.beauty.switch=oplus.switch.video.beauty \
    ro.oplus.camera.video_beauty.prefix=oplus.video.beauty. \
    ro.oplus.camera.speechassist=true \
    ro.oplus.system.camera.flashlight=com.oplus.motor.flashlight \
    ro.camera.privileged.3rdpartyApp=com.mediatek.expert.mtkcamhelper;com.aiunit.aon; \
    persist.logd.log.load.camerahalserver.lower_limit=1000 \
    persist.logd.log.load.camerahalserver.threshold=800000 \
    persist.logd.log.load.camerahalserver.upper_limit=3000 \
    persist.logd.log.load.com.oplus.camera.lower_limit=1000 \
    persist.logd.log.load.com.oplus.camera.threshold=800000 \
    persist.logd.log.load.com.oplus.camera.upper_limit=3000 \
    persist.logd.log.load.vendor.qti.camera.provider-service_64.lower_limit=500 \
    persist.logd.log.load.vendor.qti.camera.provider-service_64.threshold=400000 \
    persist.logd.log.load.vendor.qti.camera.provider-service_64.upper_limit=1500 \

PRODUCT_VENDOR_PROPERTIES += \
    ro.camera.enableCamera1MaxZsl=1 \
    ro.vendor.oplus.camera.backCamSize=50MP+50MP+50MP \
    ro.vendor.oplus.camera.frontCamSize=32MP

# APS defaults to keeping completed RAW jobs for debugging on non-MP builds.
PRODUCT_VENDOR_PROPERTIES += \
    vendor.oplus.camera.debug.keep_raw_data=0

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.build.version.oplus.api=40 \
    ro.build.version.oplus.sub_api=25 \
    ro.vendor.oplus.vendorxml.enable=1

# The build caps ro.product.first_api_level at 32; the gallery reads this
# instead to show its AI editors. Keep it at PRODUCT_SHIPPING_API_LEVEL.
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.oplus.first_api_level=36

# The gallery's video player only plays AC3, E-AC3 and AC4 audio when
# the audio effect type is Dolby.
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.oplus.audio.effect.type=dolby

# Camera
$(call soong_config_set,libgui,num_buffer_slots,96)

# Photo
$(call soong_config_set,camera,package_name,com.oplus.packageName)

# Video
$(call soong_config_set_bool,camera,override_format_from_reserved,true)

# SEpolicy
include device/oneplus/macan-camera/sepolicy/SEPolicy.mk

# Inherit from camera-vendor.mk
$(call inherit-product-if-exists, vendor/oneplus/macan-camera/macan-camera-vendor.mk)
