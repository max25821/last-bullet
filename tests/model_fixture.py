"""Tiny original geometry for real importer tests; no downloaded assets."""
import json,struct,base64
from pathlib import Path

def gltf(path,animated=False):
    blob=bytearray();views=[];access=[]
    def acc(values,fmt,kind,count,component=5126,bounds=None):
        while len(blob)%4:blob.append(0)
        start=len(blob);blob.extend(struct.pack('<'+fmt,*values))
        views.append(dict(buffer=0,byteOffset=start,byteLength=len(blob)-start))
        a=dict(bufferView=len(views)-1,componentType=component,count=count,type=kind)
        if bounds:a.update(min=bounds[0],max=bounds[1])
        access.append(a);return len(access)-1
    positions=acc([-.5,0,0,.5,0,0,0,2,0],'9f','VEC3',3,bounds=([-.5,0,0],[.5,2,0]))
    indices=acc([0,1,2],'3H','SCALAR',3,5123)
    attrs={'POSITION':positions}
    data=dict(asset={'version':'2.0'},scene=0,scenes=[{'nodes':[0]}],
        nodes=[{'children':[1,2]},{'mesh':0},{}],meshes=[{'primitives':[{'attributes':attrs,'indices':indices}]}])
    if animated:
        attrs['JOINTS_0']=acc([0]*12,'12B','VEC4',3,5121)
        attrs['WEIGHTS_0']=acc([1,0,0,0]*3,'12f','VEC4',3)
        matrix=acc([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1],'16f','MAT4',1)
        times=acc([0,1],'2f','SCALAR',2,bounds=([0],[1]))
        rotations=acc([0,0,0,1,0,.17,0,.985],'8f','VEC4',2)
        data['nodes'][1]['skin']=0
        data['skins']=[dict(joints=[2],skeleton=2,inverseBindMatrices=matrix)]
        data['animations']=[dict(name='Walk',samplers=[dict(input=times,output=rotations)],
            channels=[dict(sampler=0,target=dict(node=2,path='rotation'))])]
    data.update(buffers=[dict(byteLength=len(blob),uri='data:application/octet-stream;base64,'+base64.b64encode(blob).decode())],
        bufferViews=views,accessors=access)
    Path(path).write_text(json.dumps(data))

def glb(path):
    temporary=Path(path).with_suffix('.gltf')
    gltf(temporary)
    data=json.loads(temporary.read_text());temporary.unlink()
    binary=base64.b64decode(data['buffers'][0].pop('uri').split(',',1)[1])
    encoded=json.dumps(data,separators=(',',':')).encode()
    encoded+=b' '*((-len(encoded))%4);binary+=b'\0'*((-len(binary))%4)
    result=struct.pack('<III',0x46546c67,2,12+8+len(encoded)+8+len(binary))
    result+=struct.pack('<II',len(encoded),0x4e4f534a)+encoded
    result+=struct.pack('<II',len(binary),0x004e4942)+binary
    Path(path).write_bytes(result)
