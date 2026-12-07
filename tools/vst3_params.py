"""
Read a VST3 plug-in's class UIDs and its parameter IDs, outside Live.

Live's "Save as Default Configuration" writes
  ~/Music/Ableton/User Library/Defaults/Plug-In Configurations/VST3s/<Vendor>/<Plugin>/Default.appc
a JSON list of {name, id}. For VST3 the id is the plug-in's own ParamID, which is not
always its index (Addictive Drums 2 uses hashes), and the device-id is
  device:vst3:<instr|audiofx>:<Audio Module Class UID>?n=<url-quoted name>.
This loads the plug-in through its VST3 factory with a stub host and asks its edit
controller for every parameter: id, title, step count and flags. Only flags & 1
(kCanAutomate) parameters show up in Live.

Some plug-ins (Addictive Drums 2) report no parameters without a full host; read their
ids from a Default.appc that Live wrote instead.

Usage:
  python tools/vst3_params.py "/Library/Audio/Plug-Ins/VST3/FabFilter Pro-Q 4.vst3" out.json
"""

import ctypes
import json
import os
import sys

class PClassInfo(ctypes.Structure):
    _fields_=[('cid',ctypes.c_ubyte*16),('cardinality',ctypes.c_int32),('category',ctypes.c_char*32),('name',ctypes.c_char*64)]
def classes(bundle):
    name=os.path.basename(bundle)[:-5]
    lib=ctypes.CDLL(os.path.join(bundle,'Contents/MacOS',name))
    try:
        cf=ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        cf.CFURLCreateFromFileSystemRepresentation.restype=ctypes.c_void_p
        cf.CFURLCreateFromFileSystemRepresentation.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.c_long,ctypes.c_bool]
        cf.CFBundleCreate.restype=ctypes.c_void_p; cf.CFBundleCreate.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
        b=bundle.encode(); url=cf.CFURLCreateFromFileSystemRepresentation(None,b,len(b),True)
        br=cf.CFBundleCreate(None,url)
        be=lib.bundleEntry; be.argtypes=[ctypes.c_void_p]; be.restype=ctypes.c_bool; be(br)
    except AttributeError: pass
    gpf=lib.GetPluginFactory; gpf.restype=ctypes.c_void_p
    f=gpf()
    vt=ctypes.cast(ctypes.cast(f,ctypes.POINTER(ctypes.c_void_p))[0],ctypes.POINTER(ctypes.c_void_p))
    count=ctypes.CFUNCTYPE(ctypes.c_int32,ctypes.c_void_p)(vt[4])
    gci=ctypes.CFUNCTYPE(ctypes.c_int32,ctypes.c_void_p,ctypes.c_int32,ctypes.POINTER(PClassInfo))(vt[5])
    out=[]
    for i in range(count(f)):
        ci=PClassInfo(); gci(f,i,ctypes.byref(ci))
        h=bytes(ci.cid).hex(); uid=f'{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}'
        out.append((ci.category.decode(),ci.name.decode(),uid))
    return out

c_void_p=ctypes.c_void_p
def tuid(s):
    return (ctypes.c_ubyte*16)(*bytes.fromhex(s.replace('-','')))
IID_IComponent='E831FF31F2D54301928EBBEE25697802'
IID_IEditController='DCD7BBE37742448DA874AACC979C759E'
class ParameterInfo(ctypes.Structure):
    _fields_=[('id',ctypes.c_uint32),('title',ctypes.c_uint16*128),('shortTitle',ctypes.c_uint16*128),
              ('units',ctypes.c_uint16*128),('stepCount',ctypes.c_int32),('defaultNormalizedValue',ctypes.c_double),
              ('unitId',ctypes.c_int32),('flags',ctypes.c_int32)]
def u16(a): return ''.join(map(chr,a)).split('\0')[0]
def vt(obj): return ctypes.cast(ctypes.cast(obj,ctypes.POINTER(c_void_p))[0],ctypes.POINTER(c_void_p))
# minimal host context: FUnknown that answers no interface
QI=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,c_void_p,ctypes.POINTER(c_void_p))
AR=ctypes.CFUNCTYPE(ctypes.c_uint32,c_void_p)
_qi=QI(lambda s,i,o: (o.__setitem__(0,None),-1)[1]); _ar=AR(lambda s:1)
_host_vt=(c_void_p*3)(ctypes.cast(_qi,c_void_p),ctypes.cast(_ar,c_void_p),ctypes.cast(_ar,c_void_p))
_host=ctypes.pointer(ctypes.cast(_host_vt,c_void_p))
def params(bundle):
    name=os.path.basename(bundle)[:-5]
    lib=ctypes.CDLL(os.path.join(bundle,'Contents/MacOS',name))
    cf=ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    cf.CFURLCreateFromFileSystemRepresentation.restype=c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes=[c_void_p,ctypes.c_char_p,ctypes.c_long,ctypes.c_bool]
    cf.CFBundleCreate.restype=c_void_p; cf.CFBundleCreate.argtypes=[c_void_p,c_void_p]
    b=bundle.encode(); br=cf.CFBundleCreate(None,cf.CFURLCreateFromFileSystemRepresentation(None,b,len(b),True))
    try: lib.bundleEntry.argtypes=[c_void_p]; lib.bundleEntry(br)
    except AttributeError: pass
    lib.GetPluginFactory.restype=c_void_p; f=lib.GetPluginFactory(); fv=vt(f)
    count=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p)(fv[4])
    gci=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,ctypes.c_int32,ctypes.POINTER(PClassInfo))(fv[5])
    create=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,c_void_p,c_void_p,ctypes.POINTER(c_void_p))(fv[6])
    comp_cid=None
    for i in range(count(f)):
        ci=PClassInfo(); gci(f,i,ctypes.byref(ci))
        if ci.category==b'Audio Module Class': comp_cid=bytes(ci.cid); break
    obj=c_void_p()
    r=create(f,ctypes.cast((ctypes.c_ubyte*16)(*comp_cid),c_void_p),ctypes.cast(tuid(IID_IComponent),c_void_p),ctypes.byref(obj))
    assert r==0 and obj.value, ('create component',r)
    comp=obj.value; cv=vt(comp)
    init=lambda o: ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,c_void_p)(vt(o)[3])(o,ctypes.cast(_host,c_void_p))
    print('init comp',init(comp),file=sys.stderr)
    qi=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,c_void_p,ctypes.POINTER(c_void_p))(cv[0])
    ctl=c_void_p()
    if qi(comp,ctypes.cast(tuid(IID_IEditController),c_void_p),ctypes.byref(ctl))!=0 or not ctl.value:
        cid=(ctypes.c_ubyte*16)()
        ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,c_void_p)(cv[5])(comp,ctypes.cast(cid,c_void_p))
        ctl=c_void_p()
        r=create(f,ctypes.cast(cid,c_void_p),ctypes.cast(tuid(IID_IEditController),c_void_p),ctypes.byref(ctl))
        assert r==0, ('create ctl',r)
        print('init ctl',init(ctl.value),file=sys.stderr)
    c=ctl.value; v=vt(c)
    n=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p)(v[8])(c)
    gpi=ctypes.CFUNCTYPE(ctypes.c_int32,c_void_p,ctypes.c_int32,ctypes.POINTER(ParameterInfo))(v[9])
    out=[]
    for i in range(n):
        pi=ParameterInfo(); gpi(c,i,ctypes.byref(pi))
        out.append({'index':i,'id':pi.id,'name':u16(pi.title),'steps':pi.stepCount,'flags':pi.flags,'units':u16(pi.units)})
    return out


def main():
    bundle,out=sys.argv[1],sys.argv[2]
    for cat,name,uid in classes(bundle): print(cat,name,uid,file=sys.stderr)
    ps=params(bundle)
    json.dump(ps,open(out,'w'),ensure_ascii=False,indent=0)
    print(len(ps),'parameters,',sum(1 for p in ps if p['flags']&1),'automatable',file=sys.stderr)
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)  # skip plug-in teardown: unloading the plug-in crashes Python


if __name__ == '__main__':
    main()
