.class public final Lcom/macan/gallery/SetAs;
.super Ljava/lang/Object;
.source "SetAs.smali"

# "Set as wallpaper" (SetWallpaperOperation, z550.k): the gallery passed
# MediaObject.d() (content://media/... from the gallery's own item id, which
# isn't the MediaStore _id on this ROM) to PictureEditorDM.a ->
# WallpaperManager.getCropAndSetWallpaperIntent, straight to one cropper.
# Share the real file through the gallery FileProvider and hand it to the
# system wallpaper picker's crop-and-set preview (home / lock / both). If no
# picker takes CROP_AND_SET_WALLPAPER, open the "Set as" (ATTACH_DATA)
# chooser instead.


# z550: zrv -> FileProvider URI for the item's file, else the original URI.
.method public static uriFor(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;
    .locals 1

    invoke-static {p0}, Lcom/macan/gallery/ShareClip;->uriForItem(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;

    move-result-object v0

    if-nez v0, :cond_ok

    invoke-static {p0}, Lcom/oplus/aiunit/vision/fyb;->c(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;

    move-result-object v0

    :cond_ok
    return-object v0
.end method


# Replaces IPictureEditorDM.a(activity, uri, isLivePhoto).
.method public static start(Landroid/app/Activity;Landroid/net/Uri;Z)V
    .locals 6

    :try_start_wp
    invoke-static {p0}, Landroid/app/WallpaperManager;->getInstance(Landroid/content/Context;)Landroid/app/WallpaperManager;

    move-result-object v0

    invoke-virtual {v0, p1}, Landroid/app/WallpaperManager;->getCropAndSetWallpaperIntent(Landroid/net/Uri;)Landroid/content/Intent;

    move-result-object v0

    const-string v2, ""

    invoke-static {v2, p1}, Landroid/content/ClipData;->newRawUri(Ljava/lang/CharSequence;Landroid/net/Uri;)Landroid/content/ClipData;

    move-result-object v2

    invoke-virtual {v0, v2}, Landroid/content/Intent;->setClipData(Landroid/content/ClipData;)V

    invoke-virtual {p0, v0}, Landroid/app/Activity;->startActivity(Landroid/content/Intent;)V
    :try_end_wp
    .catch Ljava/lang/Throwable; {:try_start_wp .. :try_end_wp} :catch_wp

    return-void

    :catch_wp
    move-exception v0

    const-string v1, "MacanSetAs"

    const-string v2, "no crop-and-set picker, using Set as"

    invoke-static {v1, v2, v0}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    :try_start_0
    new-instance v0, Landroid/content/Intent;

    const-string v1, "android.intent.action.ATTACH_DATA"

    invoke-direct {v0, v1}, Landroid/content/Intent;-><init>(Ljava/lang/String;)V

    const-string v1, "image/*"

    invoke-virtual {v0, p1, v1}, Landroid/content/Intent;->setDataAndType(Landroid/net/Uri;Ljava/lang/String;)Landroid/content/Intent;

    const-string v2, "mimeType"

    invoke-virtual {v0, v2, v1}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Ljava/lang/String;)Landroid/content/Intent;

    const/4 v2, 0x1

    invoke-virtual {v0, v2}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;

    const-string v2, ""

    invoke-static {v2, p1}, Landroid/content/ClipData;->newRawUri(Ljava/lang/CharSequence;Landroid/net/Uri;)Landroid/content/ClipData;

    move-result-object v2

    invoke-virtual {v0, v2}, Landroid/content/Intent;->setClipData(Landroid/content/ClipData;)V

    const/4 v5, 0x0

    invoke-virtual {p0}, Landroid/app/Activity;->getResources()Landroid/content/res/Resources;

    move-result-object v2

    const-string v3, "picture_popup_setas"

    const-string v4, "string"

    invoke-virtual {p0}, Landroid/app/Activity;->getPackageName()Ljava/lang/String;

    move-result-object v1

    invoke-virtual {v2, v3, v4, v1}, Landroid/content/res/Resources;->getIdentifier(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)I

    move-result v3

    if-eqz v3, :cond_title

    invoke-virtual {v2, v3}, Landroid/content/res/Resources;->getString(I)Ljava/lang/String;

    move-result-object v5

    :cond_title
    invoke-static {v0, v5}, Landroid/content/Intent;->createChooser(Landroid/content/Intent;Ljava/lang/CharSequence;)Landroid/content/Intent;

    move-result-object v0

    invoke-virtual {p0, v0}, Landroid/app/Activity;->startActivity(Landroid/content/Intent;)V
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    return-void

    :catch_0
    move-exception v0

    const-string v1, "MacanSetAs"

    const-string v2, "start failed"

    invoke-static {v1, v2, v0}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-void
.end method
