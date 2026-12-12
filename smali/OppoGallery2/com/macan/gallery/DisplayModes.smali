.class public final Lcom/macan/gallery/DisplayModes;
.super Ljava/lang/Object;
.source "DisplayModes.smali"

# The gallery's HardwareScreenImpl picks the display mode for a frame rate
# by taking the first supported mode with that refresh rate, whatever its
# resolution. With Screen resolution set lower (FHD+), that is a full
# resolution mode, so the screen changes resolution each time a photo opens
# or closes and the page transitions restart mid-way. sameSizeModes only
# offers the modes with the current resolution.

# direct methods
.method private constructor <init>()V
    .registers 1

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method public static sameSizeModes(Landroid/view/Display;)[Landroid/view/Display$Mode;
    .registers 9

    invoke-virtual {p0}, Landroid/view/Display;->getSupportedModes()[Landroid/view/Display$Mode;

    move-result-object v0

    invoke-virtual {p0}, Landroid/view/Display;->getMode()Landroid/view/Display$Mode;

    move-result-object p0

    invoke-virtual {p0}, Landroid/view/Display$Mode;->getPhysicalWidth()I

    move-result v1

    invoke-virtual {p0}, Landroid/view/Display$Mode;->getPhysicalHeight()I

    move-result p0

    array-length v2, v0

    const/4 v3, 0x0

    move v4, v3

    move v5, v4

    :goto_14
    if-ge v4, v2, :cond_29

    aget-object v6, v0, v4

    invoke-virtual {v6}, Landroid/view/Display$Mode;->getPhysicalWidth()I

    move-result v7

    if-ne v7, v1, :cond_26

    invoke-virtual {v6}, Landroid/view/Display$Mode;->getPhysicalHeight()I

    move-result v6

    if-ne v6, p0, :cond_26

    add-int/lit8 v5, v5, 0x1

    :cond_26
    add-int/lit8 v4, v4, 0x1

    goto :goto_14

    :cond_29
    if-nez v5, :cond_2c

    return-object v0

    :cond_2c
    new-array v2, v5, [Landroid/view/Display$Mode;

    array-length v4, v0

    move v5, v3

    :goto_30
    if-ge v3, v4, :cond_48

    aget-object v6, v0, v3

    invoke-virtual {v6}, Landroid/view/Display$Mode;->getPhysicalWidth()I

    move-result v7

    if-ne v7, v1, :cond_45

    invoke-virtual {v6}, Landroid/view/Display$Mode;->getPhysicalHeight()I

    move-result v7

    if-ne v7, p0, :cond_45

    add-int/lit8 v7, v5, 0x1

    aput-object v6, v2, v5

    move v5, v7

    :cond_45
    add-int/lit8 v3, v3, 0x1

    goto :goto_30

    :cond_48
    return-object v2
.end method
