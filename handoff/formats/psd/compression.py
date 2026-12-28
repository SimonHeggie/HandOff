"""Lossless channel compression shared by still and Timeline PSD."""
def layer_compression(job):
    from psd_tools.constants import Compression
    codec = job.get('psd_compression', 'RLE')
    if codec == 'AUTO':
        # 16 and 32-bit layers use the codec Photoshop itself writes. Photopea 16-bit reads plain ZIP
        # and RLE layers as scrambled pixels (checked 28 Dec 2026); 8-bit ZIP opens everywhere.
        codec = 'ZIP' if int(job.get('depth', 8)) == 8 else 'ZIP_WITH_PREDICTION'
    if codec not in ('RLE', 'ZIP', 'ZIP_WITH_PREDICTION', 'RAW'):
        raise ValueError('Unknown PSD compression: ' + str(codec))
    return Compression[codec]


def depth_compression(depth):
    """Codec for layers HandOff writes itself (shape and text previews, Smart Object contents).

    Not RLE: in a PSB, Photopea and PhotoCraft could not read RLE shape and text layers (28 Dec 2026)."""
    from psd_tools.constants import Compression
    return Compression.ZIP if int(depth) == 8 else Compression.ZIP_WITH_PREDICTION
