"""Bounded, private integer candidates for OCA temporal selection.

No native capture policy change. Quantise at exactly the former PNG writer
boundary, then encode only retained candidates. Vector and EXR paths remain
unchanged. The frame-local byte budget is a limit, not a memory reservation.
"""
from pathlib import Path
import time
import numpy as np


class DeferredRasters:
    def __init__(self, budget=64*1024**2, metrics=None):
        self.budget=int(budget)
        self.metrics=metrics if metrics is not None else {}
        self.records={}
        self.live_bytes=0

    def add(self,target,pixels,depth,source):
        # The source supplies the same colour chunks as the existing PNG writer.
        if depth not in (8,16) or source is None or Path(source).suffix.lower()!='.png' or not Path(source).is_file():
            return False
        shape=pixels.shape
        if len(shape)!=3 or shape[2]!=4 or min(shape[:2])<1 or pixels.dtype!=np.float32:
            return False
        size=int(pixels.size)*(depth//8)
        if size>self.budget-self.live_bytes:
            self.metrics['budget_fallbacks']=self.metrics.get('budget_fallbacks',0)+1
            return False
        if target in self.records:raise ValueError('Duplicate deferred OCA resource')
        start=time.perf_counter()
        # Quantisation exactly matches images.save()/png16(), including ties.
        q=np.empty(shape,dtype=np.uint8 if depth==8 else np.uint16)
        for y in range(0,shape[0],64):
            strip=pixels[y:y+64]
            if not np.isfinite(strip).all():return False
            q[y:y+64]=np.rint(np.clip(strip,0,1)*((1<<depth)-1)).astype(q.dtype)
        self.records[target]=(q,depth,Path(source))
        self.live_bytes+=size
        self.metrics['candidates']=self.metrics.get('candidates',0)+1
        self.metrics['peak_candidate_bytes']=max(self.metrics.get('peak_candidate_bytes',0),self.live_bytes)
        self.metrics['quantise_seconds']=self.metrics.get('quantise_seconds',0.)+time.perf_counter()-start
        return True

    def pop(self,target):
        record=self.records.pop(target,None)
        if record is not None:self.live_bytes-=record[0].nbytes
        return record

    @staticmethod
    def pixels(record):
        q,depth,_=record
        values=q.astype(np.float32)
        values/=float((1<<depth)-1)
        return values

    def encode(self,target,record,pixels):
        from .images import save
        start=time.perf_counter()
        _,depth,source=record
        save(target,pixels,depth,source)
        self.metrics['encoded']=self.metrics.get('encoded',0)+1
        self.metrics['encode_seconds']=self.metrics.get('encode_seconds',0.)+time.perf_counter()-start

    def discard(self):
        self.metrics['encodes_avoided']=self.metrics.get('encodes_avoided',0)+1
