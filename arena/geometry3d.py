"""Small reusable low-poly meshes; no external models or asset downloads."""

import math

from panda3d.core import (Geom, GeomNode, GeomTriangles, GeomVertexData,
                         GeomVertexFormat, GeomVertexWriter, NodePath, Vec3)


def mesh(name, vertices, faces, normals=None):
    data = GeomVertexData(name, GeomVertexFormat.getV3n3t2(), Geom.UHStatic)
    position = GeomVertexWriter(data, 'vertex')
    normal = GeomVertexWriter(data, 'normal')
    uv = GeomVertexWriter(data, 'texcoord')
    triangles = GeomTriangles(Geom.UHStatic)
    index = 0
    for face in faces:
        points = [Vec3(*vertices[i]) for i in face]
        n = (points[1]-points[0]).cross(points[2]-points[0])
        n.normalize()
        for i, point in enumerate(points):
            position.addData3(point)
            normal.addData3(n if normals is None else Vec3(*normals[face[i]]))
            uv.addData2(((0,0),(1,0),(1,1),(0,1))[i % 4])
        for i in range(1, len(points)-1):
            triangles.addVertices(index, index+i, index+i+1)
        index += len(points)
    geom = Geom(data)
    geom.addPrimitive(triangles)
    node = GeomNode(name)
    node.addGeom(geom)
    return NodePath(node)


class Shapes:
    def __init__(self):
        vertices = [(-.5,-.5,-.5),(.5,-.5,-.5),(.5,.5,-.5),(-.5,.5,-.5),
                    (-.5,-.5,.5),(.5,-.5,.5),(.5,.5,.5),(-.5,.5,.5)]
        self.box = mesh('box',vertices,[(0,3,2,1),(4,5,6,7),(0,1,5,4),
                                        (1,2,6,5),(2,3,7,6),(3,0,4,7)])
        self.sphere = self.make_sphere()
        self.cylinder = self.make_cylinder()
        self.ring = self.make_ring()
        self.zone_wall = self.make_cylinder(96, caps=False)

    @staticmethod
    def make_sphere(slices=12, stacks=7):
        vertices=[]
        for j in range(stacks+1):
            phi=math.pi*j/stacks
            for i in range(slices):
                theta=math.tau*i/slices
                vertices.append((math.sin(phi)*math.cos(theta),math.sin(phi)*math.sin(theta),math.cos(phi)))
        faces=[]
        for j in range(stacks):
            for i in range(slices):
                a=j*slices+i;b=j*slices+(i+1)%slices
                c=(j+1)*slices+(i+1)%slices;d=(j+1)*slices+i
                if j:faces.append((a,c,b))
                if j<stacks-1:faces.append((a,d,c))
        return mesh('helmet',vertices,faces)

    @staticmethod
    def make_cylinder(slices=12,caps=True):
        vertices=[(math.cos(math.tau*i/slices),math.sin(math.tau*i/slices),z)
                  for z in (0,1) for i in range(slices)]
        faces=[(i,(i+1)%slices,(i+1)%slices+slices,i+slices) for i in range(slices)]
        if caps:
            faces.extend([tuple(range(slices-1,-1,-1)),tuple(range(slices,slices*2))])
        return mesh('cylinder',vertices,faces)

    @staticmethod
    def make_ring(slices=64,inner=.94):
        vertices=[(r*math.cos(math.tau*i/slices),r*math.sin(math.tau*i/slices),0)
                  for r in (inner,1) for i in range(slices)]
        faces=[(i,slices+i,slices+(i+1)%slices,(i+1)%slices) for i in range(slices)]
        return mesh('ring',vertices,faces)

    def add(self,parent,shape='box',pos=(0,0,0),scale=(1,1,1),color=(1,1,1,1),hpr=(0,0,0)):
        node=getattr(self,shape).copyTo(parent)
        node.setPos(*pos)
        node.setScale(*scale)
        node.setHpr(*hpr)
        node.setColor(*color)
        return node
