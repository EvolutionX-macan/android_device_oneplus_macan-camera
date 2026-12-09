.class public final Lcom/macan/privatesafe/PrivacyLock;
.super Ljava/lang/Object;
.source "PrivacyLock.smali"

# Private Safe expects ColorOS Settings' "privacy password"
# (content://oplus.provider.settings.PrivacyStateProvider,
# oplus.intent.action.settings.PRIVACY_PWD_CONFIRM,
# com.oplus.settings.privacy.ChooseGenericPrivacy). AOSP Settings has none
# of them, so use the device screen lock instead. Private Safe only checks for
# RESULT_OK, so the stock confirm-credential screen is a drop-in replacement.


# Has a "privacy password": the device has a secure screen lock.
.method public static isSecure(Landroid/content/Context;)Z
    .locals 2

    const/4 v1, 0x0

    if-eqz p0, :cond_none

    :try_start_0
    const-class v0, Landroid/app/KeyguardManager;

    invoke-virtual {p0, v0}, Landroid/content/Context;->getSystemService(Ljava/lang/Class;)Ljava/lang/Object;

    move-result-object v0

    check-cast v0, Landroid/app/KeyguardManager;

    if-eqz v0, :cond_none

    invoke-virtual {v0}, Landroid/app/KeyguardManager;->isDeviceSecure()Z

    move-result v1
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    :cond_none
    return v1

    :catch_0
    const/4 v1, 0x0

    return v1
.end method


# startActivityForResult, with the two privacy-password intents redirected to
# the device credential screen (or to "set screen lock" when there is none).
.method public static startForResult(Landroid/app/Activity;Landroid/content/Intent;I)V
    .locals 3

    invoke-virtual {p1}, Landroid/content/Intent;->getAction()Ljava/lang/String;

    move-result-object v0

    const-string v1, "oplus.intent.action.settings.PRIVACY_PWD_CONFIRM"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-nez v1, :cond_privacy

    invoke-virtual {p1}, Landroid/content/Intent;->getComponent()Landroid/content/ComponentName;

    move-result-object v0

    if-eqz v0, :cond_normal

    invoke-virtual {v0}, Landroid/content/ComponentName;->getClassName()Ljava/lang/String;

    move-result-object v0

    const-string v1, "com.oplus.settings.privacy.ChooseGenericPrivacy"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-nez v1, :cond_privacy

    :cond_normal
    invoke-virtual {p0, p1, p2}, Landroid/app/Activity;->startActivityForResult(Landroid/content/Intent;I)V

    return-void

    :cond_privacy
    const-class v0, Landroid/app/KeyguardManager;

    invoke-virtual {p0, v0}, Landroid/content/Context;->getSystemService(Ljava/lang/Class;)Ljava/lang/Object;

    move-result-object v0

    check-cast v0, Landroid/app/KeyguardManager;

    const/4 v1, 0x0

    if-eqz v0, :cond_no_lock

    invoke-virtual {p0}, Landroid/app/Activity;->getTitle()Ljava/lang/CharSequence;

    move-result-object v2

    invoke-virtual {v0, v2, v1}, Landroid/app/KeyguardManager;->createConfirmDeviceCredentialIntent(Ljava/lang/CharSequence;Ljava/lang/CharSequence;)Landroid/content/Intent;

    move-result-object v1

    :cond_no_lock
    if-nez v1, :cond_start

    new-instance v1, Landroid/content/Intent;

    const-string v2, "android.app.action.SET_NEW_PASSWORD"

    invoke-direct {v1, v2}, Landroid/content/Intent;-><init>(Ljava/lang/String;)V

    :cond_start
    invoke-virtual {p0, v1, p2}, Landroid/app/Activity;->startActivityForResult(Landroid/content/Intent;I)V

    return-void
.end method


# "Set as public" asks for My Files (com.oneplus.filemanager) first, but only as
# a gate: the save dialog (original location / My path) and the folder picker
# are Private Safe's own. Report it as present.
.method public static fileManagerGate(Landroid/content/Context;Ljava/lang/String;)Z
    .locals 1

    const/4 v0, 0x1

    return v0
.end method


# Map ColorOS Settings intents to AOSP Settings ones. Returns the same intent.
.method public static mapSettingsIntent(Landroid/content/Intent;)Landroid/content/Intent;
    .locals 3

    invoke-virtual {p0}, Landroid/content/Intent;->getAction()Ljava/lang/String;

    move-result-object v0

    if-nez v0, :cond_has

    return-object p0

    :cond_has
    const/4 v2, 0x0

    const-string v1, "oplus.intent.action.settings.FACE_SETTINGS"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-eqz v1, :cond_finger

    const-string v2, "android.settings.FACE_SETTINGS"

    goto :goto_set

    :cond_finger
    const-string v1, "oplus.intent.action.settings.FINGERPRINT"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-eqz v1, :cond_palm

    const-string v2, "android.settings.FINGERPRINT_SETTINGS"

    goto :goto_set

    :cond_palm
    const-string v1, "oplus.intent.action.settings.PALM_SETTINGS"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-eqz v1, :cond_pwd

    const-string v2, "android.settings.BIOMETRIC_ENROLL"

    goto :goto_set

    :cond_pwd
    const-string v1, "oplus.intent.action.settings.PRIVACY_PWD_SETTINGS"

    invoke-virtual {v1, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-eqz v1, :cond_done

    const-string v2, "android.app.action.SET_NEW_PASSWORD"

    :goto_set
    invoke-virtual {p0, v2}, Landroid/content/Intent;->setAction(Ljava/lang/String;)Landroid/content/Intent;

    const/4 v1, 0x0

    invoke-virtual {p0, v1}, Landroid/content/Intent;->setPackage(Ljava/lang/String;)Landroid/content/Intent;

    :cond_done
    return-object p0
.end method


# Fragment.startActivityForResult with the intent mapped; never crash when
# Settings has no matching screen.
.method public static startFromFragment(Landroidx/fragment/app/Fragment;Landroid/content/Intent;I)V
    .locals 1

    invoke-static {p1}, Lcom/macan/privatesafe/PrivacyLock;->mapSettingsIntent(Landroid/content/Intent;)Landroid/content/Intent;

    :try_start_0
    invoke-virtual {p0, p1, p2}, Landroidx/fragment/app/Fragment;->startActivityForResult(Landroid/content/Intent;I)V
    :try_end_0
    .catch Landroid/content/ActivityNotFoundException; {:try_start_0 .. :try_end_0} :catch_0

    return-void

    :catch_0
    move-exception v0

    const-string p0, "MacanPrivacyLock"

    const-string p1, "no Settings screen for this unlock method"

    invoke-static {p0, p1, v0}, Landroid/util/Log;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-void
.end method
