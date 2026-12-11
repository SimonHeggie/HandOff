"""Lossless channel compression shared by still and Timeline PSD."""
def layer_compression(job):
    from psd_tools.constants import Compression
    codec = job.get('psd_compression', 'RLE')
    if codec == 'AUTO':
        codec = 'ZIP'
    if codec not in ('RLE', 'ZIP', 'ZIP_WITH_PREDICTION', 'RAW'):
        raise ValueError('Unknown PSD compression: ' + str(codec))
    return Compression[codec]
