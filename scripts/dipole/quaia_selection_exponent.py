"""Profile each Quaia redshift-bin dipole over a selection-function power S**k (exploratory, 2026-11-30).

    cd scripts/dipole && python quaia_selection_exponent.py  -> data/dipole/selk_profile.json
"""
import numpy as np, json, sys
sys.path.insert(0,'.')
from astropy.coordinates import SkyCoord; import astropy.units as u
import quasar_dipole_maps as Q
M=np.load('../../data/dipole/quasar_maps.npz')
ra_p,dec_p,b_p,elat_p=Q.pix_geometry()
r,d=np.radians(ra_p),np.radians(dec_p); x,y,z=np.cos(d)*np.cos(r),np.cos(d)*np.sin(r),np.sin(d)
def fit(cnt,sel,X,it=15):
    th=np.linalg.lstsq(X*sel[:,None],cnt,rcond=None)[0]
    for _ in range(it):
        mu=np.clip(sel*(X@th),1e-6,None); w=sel**2/mu
        th=np.linalg.solve(X.T@(X*w[:,None]),X.T@(w*cnt/sel))
    mu=np.clip(sel*(X@th),1e-9,None); return th,np.sum(cnt*np.log(mu)-mu)
def gal(v):
    c=SkyCoord(x=v[0],y=v[1],z=v[2],representation_type='cartesian',frame='icrs').galactic
    return c.l.deg,c.b.deg
res={}
for name in ['quaia20_z0','quaia20_z1','quaia20_z2','quaia20_z3','quaia20_z4','quaia20']:
    for cut in [30,40]:
        mask=M[f'{name}_mask'].astype(bool)&(np.abs(b_p)>cut)&(M[f'{name}_sel']>0)
        S=M[f'{name}_sel'][mask]; S=S/S.mean(); cnt=M[f'{name}_counts'][mask].astype(float)
        tm=[k for k in M.files if k.startswith(name+'_tmpl_')]
        X=np.column_stack([np.ones(mask.sum()),x[mask],y[mask],z[mask]]+[M[k][mask] for k in tm])
        ks=np.arange(0,5.01,0.25); out=[]
        for k in ks:
            th,ll=fit(cnt,S**k,X); dv=th[1:4]/th[0]; out.append((k,ll,np.linalg.norm(dv),gal(dv)))
        lls=np.array([o[1] for o in out]); ib=int(lls.argmax()); i1=int(np.argmin(abs(ks-1)))
        ok=ks[lls>lls.max()-0.5]
        res[f'{name}:{cut}']=dict(k_best=float(ks[ib]),k_1sigma=[float(ok.min()),float(ok.max())],D_k1=out[i1][2],D_best=out[ib][2],
             lb_best=[round(v) for v in out[ib][3]],dlnL_best_vs_k1=float(lls[ib]-lls[i1]))
        print(f"{name:11s}|b|>{cut}: k_best={ks[ib]:.2f} [{ok.min():.2f},{ok.max():.2f}]  D(k=1)={out[i1][2]:.4f}  D(k_best)={out[ib][2]:.4f} (l,b)=({out[ib][3][0]:.0f},{out[ib][3][1]:.0f})  dlnL={lls[ib]-lls[i1]:.1f}")
json.dump(res,open('../../data/dipole/selk_profile.json','w'),indent=1)
