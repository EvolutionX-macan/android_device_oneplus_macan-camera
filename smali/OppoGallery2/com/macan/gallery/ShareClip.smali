.class public final Lcom/macan/gallery/ShareClip;
.super Ljava/lang/Object;
.source "ShareClip.smali"

# AOSP share sheet support for the gallery's system-share path
# (ShareHelper$showShareDialog$2 -> Intent.createChooser).
#
# 1. ShareHelper.c built content://media/<vol>/images/media/<id> from the
#    gallery's own item id, which isn't the MediaStore _id on this ROM, so the
#    URI pointed at nothing (sheet showed "Sharing 1 file" named after the id,
#    sending failed). uriForItem shares the item's real file through the
#    gallery FileProvider instead, as the gallery's own share page does.
# 2. createChooser only hands URI grants to the chooser from ClipData, so
#    addClipData copies EXTRA_STREAM to ClipData with a read-only grant, so
#    IntentResolver can load the preview.


# ShareHelper.c: zrv -> content://com.oplus.gallery.FileProvider/... for the
# item's file (fbq.A()). null = let ShareHelper.c use its original code.
.method public static uriForItem(Lcom/oplus/aiunit/vision/zrv;)Landroid/net/Uri;
    .locals 4

    :try_start_0
    invoke-virtual {p0}, Lcom/oplus/aiunit/vision/zrv;->f()Lcom/oplus/gallery/business_lib/model/data/base/MediaObject;

    move-result-object v0

    instance-of v1, v0, Lcom/oplus/aiunit/vision/fbq;

    if-eqz v1, :cond_none

    check-cast v0, Lcom/oplus/aiunit/vision/fbq;

    invoke-virtual {v0}, Lcom/oplus/aiunit/vision/fbq;->A()Ljava/lang/String;

    move-result-object v0

    invoke-static {v0}, Landroid/text/TextUtils;->isEmpty(Ljava/lang/CharSequence;)Z

    move-result v1

    if-nez v1, :cond_none

    invoke-static {}, Lcom/oplus/aiunit/vision/e5b;->a()Landroid/content/Context;

    move-result-object v1

    if-eqz v1, :cond_none

    new-instance v2, Ljava/io/File;

    invoke-direct {v2, v0}, Ljava/io/File;-><init>(Ljava/lang/String;)V

    const-string v3, "com.oplus.gallery.FileProvider"

    invoke-static {v1, v3, v2}, Landroidx/core/content/FileProvider;->getUriForFile(Landroid/content/Context;Ljava/lang/String;Ljava/io/File;)Landroid/net/Uri;

    move-result-object v0

    return-object v0
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    :cond_none
    const/4 v0, 0x0

    return-object v0

    :catch_0
    move-exception v0

    const-string v1, "MacanShareClip"

    const-string v2, "uriForItem failed"

    invoke-static {v1, v2, v0}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    const/4 v0, 0x0

    return-object v0
.end method


# Before createChooser: EXTRA_STREAM -> ClipData + FLAG_GRANT_READ_URI_PERMISSION
# (and no write grant). Our own FileProvider URIs can always be granted; any
# other URI must already be readable by us (checkUriPermission only reports
# explicit grants), else the grant would throw in startActivity: then the
# intent is left as it was.
.method public static addClipData(Landroid/content/Context;Landroid/content/Intent;)Landroid/content/Intent;
    .locals 9

    :try_start_0
    const-string v0, "android.intent.extra.STREAM"

    invoke-virtual {p1, v0}, Landroid/content/Intent;->getParcelableArrayListExtra(Ljava/lang/String;)Ljava/util/ArrayList;

    move-result-object v1

    if-nez v1, :cond_list

    invoke-virtual {p1, v0}, Landroid/content/Intent;->getParcelableExtra(Ljava/lang/String;)Landroid/os/Parcelable;

    move-result-object v2

    instance-of v3, v2, Landroid/net/Uri;

    if-eqz v3, :cond_done

    new-instance v1, Ljava/util/ArrayList;

    invoke-direct {v1}, Ljava/util/ArrayList;-><init>()V

    invoke-virtual {v1, v2}, Ljava/util/ArrayList;->add(Ljava/lang/Object;)Z

    :cond_list
    invoke-virtual {v1}, Ljava/util/ArrayList;->size()I

    move-result v3

    if-eqz v3, :cond_done

    const-string v7, "com.oplus.gallery.FileProvider"

    const/4 v4, 0x0

    :goto_check
    if-ge v4, v3, :cond_build

    invoke-virtual {v1, v4}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object v2

    check-cast v2, Landroid/net/Uri;

    invoke-virtual {v2}, Landroid/net/Uri;->getAuthority()Ljava/lang/String;

    move-result-object v6

    invoke-virtual {v7, v6}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v6

    if-nez v6, :cond_ok

    const/4 v6, 0x1

    invoke-virtual {p0, v2, v6}, Landroid/content/Context;->checkCallingOrSelfUriPermission(Landroid/net/Uri;I)I

    move-result v6

    if-eqz v6, :cond_ok

    const-string v0, "MacanShareClip"

    new-instance v8, Ljava/lang/StringBuilder;

    const-string v6, "can't grant "

    invoke-direct {v8, v6}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v8, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;

    invoke-virtual {v8}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v8

    invoke-static {v0, v8}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;)I

    goto :cond_done

    :cond_ok
    add-int/lit8 v4, v4, 0x1

    goto :goto_check

    :cond_build
    const/4 v4, 0x0

    invoke-virtual {v1, v4}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object v2

    check-cast v2, Landroid/net/Uri;

    const-string v5, ""

    invoke-static {v5, v2}, Landroid/content/ClipData;->newRawUri(Ljava/lang/CharSequence;Landroid/net/Uri;)Landroid/content/ClipData;

    move-result-object v5

    const/4 v4, 0x1

    :goto_loop
    if-ge v4, v3, :cond_set

    invoke-virtual {v1, v4}, Ljava/util/ArrayList;->get(I)Ljava/lang/Object;

    move-result-object v2

    check-cast v2, Landroid/net/Uri;

    new-instance v6, Landroid/content/ClipData$Item;

    invoke-direct {v6, v2}, Landroid/content/ClipData$Item;-><init>(Landroid/net/Uri;)V

    invoke-virtual {v5, v6}, Landroid/content/ClipData;->addItem(Landroid/content/ClipData$Item;)V

    add-int/lit8 v4, v4, 0x1

    goto :goto_loop

    :cond_set
    const/4 v0, 0x2

    invoke-virtual {p1, v0}, Landroid/content/Intent;->removeFlags(I)V

    invoke-virtual {p1, v5}, Landroid/content/Intent;->setClipData(Landroid/content/ClipData;)V

    const/4 v0, 0x1

    invoke-virtual {p1, v0}, Landroid/content/Intent;->addFlags(I)Landroid/content/Intent;
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    :cond_done
    return-object p1

    :catch_0
    move-exception v0

    const-string v1, "MacanShareClip"

    const-string v2, "addClipData failed"

    invoke-static {v1, v2, v0}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-object p1
.end method
