"""Deterministic visible-image comparisons, independent of Blender and OCA.

Raw visible samples define exact identity. Premultiplied colour and alpha define
appearance error over black/white backdrops. Never infer equality from rig state.
"""
from dataclasses import asdict, dataclass
import hashlib
import math
import numpy as np


def thresholds_for_tolerance(value):
    """Map the compact UI tolerance control to conservative compare limits.

    The reference point (20) filters low-level lighting/render variation on
    large canvases. Higher values relax colour-only comparison progressively.
    Alpha edge tolerance follows the same calibration and is capped; evaluated
    motion limits remain independent. Zero is exact.
    """
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('Frame difference tolerance must be in [0, 100]')
    if value == 0:
        return dict(rms=0.0,peak=0.0,pixel=0.0,changed_fraction=0.0,alpha=0.0)
    scale = value / 20.0
    return dict(rms=0.003 * scale, peak=min(1.0, 0.38 + 0.006 * value),
                pixel=0.02 * scale, changed_fraction=0.002 * scale,
                # A small antialiasing/coverage fluctuation should not force a
                # new cel. The cap keeps this independent from silhouettes or
                # larger transparency changes.
                alpha=min(0.05, 0.0006 * value))


def tolerance_for_sensitivity(value):
    """Map the user-facing sensitivity control to the calibrated tolerance.

    Lower sensitivity is more permissive. The requested anchors are 10% ->
    the former 75% tolerance and 50% -> the former 50% tolerance. 100% is
    exact; 0% is the most permissive end of the tolerance scale.
    """
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('Frame difference sensitivity must be in [0, 100]')
    if value <= 10:
        return 100.0 - 2.5 * value
    if value <= 50:
        return 75.0 - 0.625 * (value - 10.0)
    return 100.0 - value


def display_sensitivity(legacy):
    """Map the saved 0.7.58/59 scale to the centred UI without changing policy."""
    value = float(legacy)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('Sensitivity must be in [0, 100]')
    return 2 * value if value <= 25 else 50 + (value - 25) * 2 / 3


def stored_sensitivity(display):
    """Inverse of display_sensitivity; the existing RNA storage stays compatible."""
    value = float(display)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('Sensitivity must be in [0, 100]')
    return value / 2 if value <= 50 else 25 + (value - 50) * 1.5


def perceptual_thresholds(sensitivity):
    """Artist-facing sensitivity: 25 = 3% visible-artwork mean, 100 = exact.

    Preserve legacy manifests and their threshold semantics. New jobs use a
    separate bounded policy, with independent motion/deformation limits.
    """
    value = float(sensitivity)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError('Frame difference sensitivity must be in [0, 100]')
    tolerance = (0.10 - 0.07 * value / 25 if value <= 25 else
                 0.03 * (100 - value) / 75)
    return perceptual_thresholds_for_mean(tolerance)


def perceptual_thresholds_for_mean(tolerance):
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or not 0 <= tolerance <= .10:
        raise ValueError('Visible mean tolerance must be in [0, 0.10]')
    if tolerance == 0:
        return thresholds_for_tolerance(0)
    # Guardrails scale up to the production default, then stay bounded even
    # at aggressive settings. Local contrast and alpha cannot be traded away.
    scale = min(1.0, tolerance / .03)
    return dict(visible_mean_limit=tolerance, rms=.08*scale, peak=.65*scale,
                pixel=.10*scale, changed_fraction=.15*scale, alpha=.40*scale)


@dataclass(frozen=True)
class FilterOptions:
    mode: str = 'EXACT'
    rms: float = 0.0
    peak: float = 0.0
    pixel: float = 0.0
    changed_fraction: float = 0.0
    alpha: float = 0.0
    motion_px: float = 0.0
    deformation_px: float = 0.0
    visible_mean_limit: float = 0.0

    @classmethod
    def from_job(cls, job):
        values = job.get('sequence_filter', {})
        if not isinstance(values, dict):
            raise ValueError('sequence_filter must be an options object')
        unknown = set(values) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError('Unknown sequence thresholds: ' + ', '.join(sorted(unknown)))
        result = cls(**values)
        if result.mode not in ('OFF', 'EXACT', 'TOLERANT'):
            raise ValueError('Unknown sequence filtering mode: ' + str(result.mode))
        for key, value in asdict(result).items():
            if key == 'mode':
                continue
            if not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0:
                raise ValueError('Sequence threshold must be finite and nonnegative: ' + key)
        if result.visible_mean_limit > .10:
            raise ValueError('visible_mean_limit must be in [0, 0.10]')
        if result.changed_fraction > 1:
            raise ValueError('changed_fraction must be in [0, 1]')
        return result


def canonical(pixels, *, associated=False):
    array = np.asarray(pixels)
    if array.ndim != 3 or array.shape[2] != 4:
        raise ValueError('Sequence comparisons require RGBA pixels')
    # Preserve float samples, including EXR HDR values. No 8-bit intermediate.
    if array.dtype.kind in 'ui':
        array = array.astype(np.float64) / np.iinfo(array.dtype).max
    else:
        array = array.astype(np.float32 if array.dtype.itemsize<=4 else np.float64, copy=True)
    # Compare float bit patterns for zero. Some Blender CPU builds enable
    # flush-to-zero, where NumPy's floating comparison treats subnormals as
    # zero; ordinary comparisons would erase valid tiny alpha/RGB samples.
    if array.dtype == np.float32:
        bits=array.view(np.uint32);zero_mask=np.uint32(0x7fffffff);sign_mask=np.uint32(0x80000000)
    else:
        bits=array.view(np.uint64);zero_mask=np.uint64(0x7fffffffffffffff);sign_mask=np.uint64(0x8000000000000000)
    if not associated:
        array[(bits[...,3] & zero_mask)==0,:3]=0
    bits[bits==sign_mask]=0  # Positive and negative zero have identical appearance.
    return array


def display_referred(pixels, *, associated=True):
    """Scene-linear RGBA as display-referred straight RGBA for sequencing decisions.

    Every destination decides frame reuse on what the artist sees, so an EXR
    capture and its PNG twin reach the same decision (OCA, PSD and BLEND share
    one rule). Colour is unpremultiplied, clipped to the display range and
    sRGB-encoded; HDR highlight values above 1 cannot veto an unchanged drawing.
    """
    array = np.asarray(pixels, dtype=np.float64)
    alpha = np.clip(array[..., 3:4], 0, 1)
    rgb = array[..., :3]
    if associated:
        # Light added with zero alpha (emission, glow) is visible over any backdrop.
        # Represent it by its over-black equivalent, a straight sample of coverage
        # max(rgb), so a changed glow cannot reuse an earlier drawing (RC3 review).
        light = np.clip(rgb, 0, None).max(axis=-1, keepdims=True)
        emissive = (alpha <= 0) & (light > 0)
        rgb = np.divide(rgb, alpha, out=np.zeros_like(rgb), where=alpha > 0)
        rgb = np.where(emissive, np.divide(array[..., :3], light, out=np.zeros_like(rgb), where=light > 0), rgb)
        alpha = np.where(emissive, np.minimum(light, 1), alpha)
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(rgb, 1 / 2.4) - 0.055)
    return np.concatenate([rgb, alpha], axis=-1).astype(np.float32)


def occupied_bounds(pixels):
    visible=np.asarray(pixels)[...,3]!=0
    yy=np.flatnonzero(visible.any(axis=1));xx=np.flatnonzero(visible.any(axis=0))
    return (int(xx[0]),int(yy[0]),int(xx[-1]+1),int(yy[-1]+1)) if xx.size else (0,0,0,0)


def image_identity(pixels, profile=''):
    array = canonical(pixels)
    left,top,right,bottom=occupied_bounds(array)
    array=array[top:bottom,left:right] if right>left else np.zeros((1,1,4),np.float64)
    if not np.isfinite(array).all():
        return None  # Preserve exceptional data without inventing error metrics.
    digest = hashlib.sha256()
    digest.update(str(array.shape).encode())
    digest.update(str(profile).encode())
    for y in range(0,array.shape[0],64):
        digest.update(array[y:y+64].astype('<f8', copy=False).tobytes())
    return digest.hexdigest()


def frame_origin(frame):
    return (float(frame['position'][0]) - frame['width'] / 2,
            float(frame['position'][1]) - frame['height'] / 2)


def compare_images(reference, candidate, reference_origin=(0, 0), candidate_origin=(0, 0),
                   canvas=None, options=None, *, associated=False):
    """Compare in containing-layer coordinates, including changed crop origins.

    Fractional pixel-grid origins require a receiving renderer's resampling. We
    conservatively refuse approximate filtering there rather than round motion.
    """
    options = options or FilterOptions()
    origins = [*reference_origin, *candidate_origin]
    if any(not math.isfinite(v) or v != round(v) for v in origins):
        return {'comparable': False, 'reason': 'Subpixel placement requires reader resampling'}
    a, b = canonical(reference, associated=associated), canonical(candidate, associated=associated)
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        return {'comparable': False, 'reason': 'Non-finite pixel data retained unchanged'}
    ax, ay, bx, by = map(int, origins)
    left, top = min(ax, bx), min(ay, by)
    right = max(ax + a.shape[1], bx + b.shape[1])
    bottom = max(ay + a.shape[0], by + b.shape[0])
    shape = (bottom-top, right-left, 4)
    dtype=np.result_type(a.dtype,b.dtype)
    if np.max(np.abs(a),initial=0)>1 or np.max(np.abs(b),initial=0)>1:dtype=np.float64
    # Work in bounded strips of the union canvas. Only the optional local
    # peak map is document-sized; avoid full-size RGBA and RGB temporaries.
    h,w=shape[:2]
    if h*w > 64_000_000:
        return {'comparable':False,'reason':'Comparison footprint exceeds safe working limit'}
    if not h or not w:
        return {'comparable':False,'reason':'Empty comparison footprint'}
    peak_map=np.empty((h,w),dtype) if options.visible_mean_limit else None
    count=changed_count=silhouette=severe_colour=severe_alpha=0
    colour_sum=colour_square_sum=alpha_sum=alpha_square_sum=0.
    local_peak=alpha_peak=0.
    extent=None;exact=True
    rows=max(1,65536//w)
    def place(out,pixels,x,y,start,end):
        first=max(start,y-top);last=min(end,y-top+pixels.shape[0])
        if first<last:
            out[first-start:last-start,x-left:x-left+pixels.shape[1]]=pixels[first-(y-top):last-(y-top)]
    for start in range(0,h,rows):
        end=min(h,start+rows)
        aa=np.zeros((end-start,w,4),dtype);bb=np.zeros_like(aa)
        place(aa,a,ax,ay,start,end);place(bb,b,bx,by,start,end)
        exact=exact and bool(np.array_equal(aa,bb))
        va=aa[...,3]!=0;vb=bb[...,3]!=0
        if associated:
            va |= np.any(aa[..., :3] != 0, axis=2)
            vb |= np.any(bb[..., :3] != 0, axis=2)
        count+=int(np.count_nonzero(va|vb));silhouette+=int(np.count_nonzero(va!=vb))
        alpha_error=np.abs(aa[...,3]-bb[...,3])
        if associated:
            pa, pb = aa[..., :3], bb[..., :3]
        else:
            pa=aa[...,:3]*aa[...,3:4];pb=bb[...,:3]*bb[...,3:4]
        black=np.abs(pa-pb)
        white=np.abs((pa+1-aa[...,3:4])-(pb+1-bb[...,3:4]))
        colour=np.maximum(black,white,out=black)
        peaks=colour.max(axis=2)
        changed=(peaks>options.pixel)|(alpha_error>options.alpha)
        changed_count+=int(changed.sum())
        severe_colour+=int(np.count_nonzero(peaks>options.peak))
        severe_alpha+=int(np.count_nonzero(alpha_error>options.alpha))
        yy=np.flatnonzero(changed.any(axis=1));xx=np.flatnonzero(changed.any(axis=0))
        if xx.size:
            bounds=[int(xx[0]+left),int(yy[0]+top+start),int(xx[-1]+left+1),int(yy[-1]+top+start+1)]
            extent=bounds if extent is None else [min(extent[0],bounds[0]),min(extent[1],bounds[1]),max(extent[2],bounds[2]),max(extent[3],bounds[3])]
        local_peak=max(local_peak,float(peaks.max(initial=0)))
        alpha_peak=max(alpha_peak,float(alpha_error.max(initial=0)))
        colour_sum+=float(colour.sum(dtype=np.float64));colour_square_sum+=float(np.square(colour,out=colour).sum(dtype=np.float64))
        alpha_sum+=float(alpha_error.sum(dtype=np.float64));alpha_square_sum+=float(np.square(alpha_error,out=alpha_error).sum(dtype=np.float64))
        if peak_map is not None:peak_map[start:end]=peaks
    del a,b
    count=max(1,count)
    total=max(h*w,int(canvas[0])*int(canvas[1]) if canvas else 0,1)
    def window_mean(side):
        side=min(side,h,w)
        # Exact same sliding-window definition, bounded by a ring of row
        # sums rather than a full 64-bit summed-area table.
        ring=np.zeros((side,w-side+1),np.float64)
        running=np.zeros(w-side+1,np.float64)
        maximum=0.
        for y in range(h):
            row=np.empty(w+1,np.float64);row[0]=0
            np.cumsum(peak_map[y],dtype=np.float64,out=row[1:])
            horizontal=row[side:]-row[:-side]
            slot=y%side
            running-=ring[slot];ring[slot]=horizontal;running+=horizontal
            if y+1>=side:maximum=max(maximum,float(running.max(initial=0)))
        return maximum/(side*side)
    local_mean=window_mean(max(1,round(min(canvas or shape[:2])*8/540))) if peak_map is not None else 0.
    broad_mean=window_mean(max(1,round(min(canvas or shape[:2])*32/540))) if peak_map is not None else 0.
    return dict(severe_colour_fraction=severe_colour/count, severe_alpha_fraction=severe_alpha/count,
                broad_mean=broad_mean,
                visible_mean=float(colour_sum/(count*3)),
                visible_rms=float(np.sqrt(colour_square_sum/(count*3))),
                visible_changed_fraction=float(changed_count/count),
                visible_alpha_mean=float(alpha_sum/count),local_mean=local_mean,
                comparable=True,exact=exact,mean=float(colour_sum/(total*3)),
                rms=float(np.sqrt(colour_square_sum/(total*3))),peak=local_peak,
                alpha_peak=alpha_peak,alpha_rms=float(np.sqrt(alpha_square_sum/total)),
                silhouette_pixels=silhouette,changed_pixels=changed_count,
                changed_fraction=float(changed_count/total),extent=extent,
                coordinate_system='containing layer; top-left origin',local_peak=local_peak)


def within_tolerance(metrics, motion, options):
    if options.mode != 'TOLERANT' or not metrics.get('comparable'):
        return False, 'Approximate filtering disabled or comparison unsupported'
    if options.rms==options.peak==options.alpha==0 and not metrics.get('exact',False):
        return False, 'Zero tolerances require exact visible samples'
    if options.visible_mean_limit:
        scale = min(1.0, options.visible_mean_limit/.03)
        limits = (('visible_mean', options.visible_mean_limit),
                  ('visible_rms', options.rms), ('peak', options.peak),
                  ('alpha_peak', options.alpha),
                  ('visible_alpha_mean', .012*scale),
                  ('visible_changed_fraction', options.changed_fraction),
                  ('local_mean', .36*scale))
    else:
        limits = (('rms', options.rms), ('peak', options.peak),
                  ('alpha_peak', options.alpha), ('changed_fraction', options.changed_fraction))
    # Only a positively identified compositor source can discount isolated
    # peaks; direct/mixed/unknown sources retain the original fine-detail veto.
    # Native-scale mean/RMS and alpha coverage remain mandatory, with a
    # second, canvas-normalised window bounding spatially coherent changes.
    contextual = (options.visible_mean_limit and options.motion_px > 0 and options.deformation_px > 0
                  and motion.get('available') is True and motion.get('uncertain') is True
                  and motion.get('motion_attribution') == 'COMPOSITOR_UNATTRIBUTED'
                  and not motion.get('camera_changed'))
    if motion.get('camera_changed'):
        return False, 'Camera changed'
    # The context digest includes lights and shading that can change without
    # changing the drawing. Require bounded render evidence and test the pixels.
    if motion.get('render_context_changed') and not (
            contextual or motion.get('complete_direct_render') is True):
        return False, 'Render context changed without bounded render evidence'
    relaxed=[]
    for key, threshold in limits:
        if metrics[key] <= threshold:
            continue
        if contextual and 'broad_mean' in metrics:
            if key == 'peak' and metrics['severe_colour_fraction'] <= .005*scale:
                relaxed.append(key);continue
            if key == 'alpha_peak' and metrics['severe_alpha_fraction'] <= .003*scale:
                relaxed.append(key);continue
            if (key == 'local_mean' and not motion.get('object_transform_changed')
                    and not motion.get('geometry_changed')
                    and metrics['visible_alpha_mean'] <= .0005*scale
                    and metrics['visible_changed_fraction'] >= .01
                    and metrics['broad_mean'] <= .36*scale):
                relaxed.append(key);continue
        return False, key + ' exceeds tolerance'
    suffix = '; bounded compositor exceptions: ' + ', '.join(relaxed) if relaxed else ''
    # For explicitly compositor-derived, spatially unattributed motion, the
    # whole-source maximum is not a bound on motion of the exported cel.
    # Only the new perceptual policy may defer that veto to the already-passed
    # image checks. Keep strict zero limits, legacy manifests, direct/mixed
    # sources and other forms of uncertainty unchanged. Raw motion evidence
    # remains in the report and capture cache for rig/transform analysis.
    if contextual and (motion.get('projected_motion_px', 0) > options.motion_px
                       or motion.get('projected_deformation_px', 0) > options.deformation_px):
        return True, 'Appearance within tolerance; compositor motion not spatially attributable (source motion retained in report)' + suffix
    if motion.get('projected_motion_px', 0) > options.motion_px:
        return False, 'Projected movement exceeds tolerance'
    if motion.get('projected_deformation_px', 0) > options.deformation_px:
        return False, 'Evaluated deformation exceeds tolerance'
    if not motion.get('available') or motion.get('uncertain'):
        return True, 'Appearance is within tolerance; source motion evidence is incomplete' + suffix
    return True, 'Appearance and evaluated movement within configured tolerances' + suffix
