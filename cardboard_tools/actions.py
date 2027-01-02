# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.types import Operator
from bpy.app.handlers import persistent
from mathutils import Vector
from . import sheet as S,edges,window as canvas,solid,fold,paperlib as P,stockpicker,assembly

def start_point(ctx,s):
    p=ctx.scene.cursor.location.copy()
    # A sheet placed at the origin may be hidden inside the default cube.
    cube=ctx.scene.objects.get('Cube') or ctx.scene.objects.get('立方体')
    if cube and cube.type=='MESH' and not cube.hide_get() and len(cube.data.vertices)==8 and not S.is_board(cube):
        local_pt=cube.matrix_world.inverted_safe()@p
        if all(abs(k)<1.00001 for k in local_pt) and all(abs(d-2)<.0001 for d in cube.dimensions):
            p.z=max((cube.matrix_world@Vector(q)).z for q in cube.bound_box)+.5*s['t']*s['unit']
    return p

class CARD_OT_make(S.BoardSettings,Operator):
    bl_idname='cardboard.make'
    bl_label='生成瓦楞纸板'
    bl_description='设置纸板尺寸、表观密度、波浪数和材质，确认后添加纸板'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,ctx):return ctx.mode=='OBJECT'
    def invoke(self,ctx,event):
        return ctx.window_manager.invoke_props_dialog(self,width=355,confirm_text='确定生成')
    def draw(self,ctx):
        self.dimensions_ui(self.layout)
    def execute(self,ctx):
        try:
            s=self.new_sheet(ctx.scene)
            p=start_point(ctx,s)
            obj=S.create(ctx,s)
            obj.location=p;ctx.view_layer.update()
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}

class CARD_OT_center_cuts(Operator):
    bl_idname='cardboard.center_cuts'
    bl_label='裁切件原点居中'
    bl_description='将所选旧版裁切件的原点放到各自的局部包围盒中心，保持模型位置'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,ctx):
        return ctx.mode=='OBJECT' and any(S.is_board(ob) for ob in ctx.selected_objects)

    def execute(self,ctx):
        pending=[]
        try:
            for ob in ctx.selected_objects:
                if not S.is_board(ob) or not S.read(ob).get('shape'):continue
                if any(page.source==ob for page in canvas.windows.values()):
                    raise ValueError('请先结束所选纸板的绘画裁切')
                spec=S.check(ob)
                if not ob.is_editable or any(not ch.is_editable for ch in ob.children):
                    raise ValueError('无法移动只读物体或其父级的原点')
                mesh=ob.data.copy()
                try:
                    delta=S.center_piece(mesh,spec)
                except Exception:
                    bpy.data.meshes.remove(mesh)
                    raise
                if delta.length<=spec['unit']*1.e-5:
                    bpy.data.meshes.remove(mesh)
                else:pending.append((ob,mesh,spec,delta))
        except Exception as exc:
            for _,mesh,_,_ in pending:bpy.data.meshes.remove(mesh)
            self.report({'WARNING'},str(exc));return {'CANCELLED'}
        if not pending:
            self.report({'INFO'},'所选纸板没有需要调整的裁切件');return {'CANCELLED'}
        for ob,mesh,spec,delta in pending:
            old=ob.data
            ob.data=mesh
            S.stamp(ob,spec);S.move_pivot(ob,delta)
            if not old.users:
                solid.invalidate(old);bpy.data.meshes.remove(old)
        ctx.view_layer.update()
        self.report({'INFO'},'已将 %d 个裁切件的原点居中'%len(pending))
        return {'FINISHED'}


def origin_menu(self,ctx):
    if CARD_OT_center_cuts.poll(ctx):
        self.layout.separator()
        self.layout.operator('cardboard.center_cuts',icon='PIVOT_BOUNDBOX')

def left_bar(self,ctx):
    if ctx.mode!='OBJECT' or not ctx.window or ctx.window.as_pointer() in canvas.windows:return
    reg=ctx.region;ui=max(.8,ctx.preferences.system.ui_scale)
    label=reg.width/ui>124
    col=self.layout.column(align=True)
    col.operator_context='INVOKE_REGION_WIN';col.scale_y=1.65 if label else 1.78
    col.operator('cardboard.make',text='生成瓦楞纸板' if label else '',icon='PACKAGE')
    col.operator('cardboard.edges',text='边缘缩放' if label else '',icon='ARROW_LEFTRIGHT',depress=edges.active(ctx.window))
    col.operator('cardboard.canvas',text='绘画裁切' if label else '',icon='GREASEPENCIL')
    col.operator('cardboard.fold',text='纸板折弯' if label else '',icon='GESTURE_ROTATE',depress=fold.active(ctx.window))
    col.operator('cardboard.stock',text='材质贴图替换' if label else '',icon='MATERIAL')
    col.operator('cardboard.join',text='纸板拼接' if label else '',icon='AUTOMERGE_ON',depress=assembly.active(ctx.window))
    self.layout.separator(factor=.55)

@persistent
def shutdown(*_):
    assembly.stop_all();stockpicker.stop_all();fold.stop_all();edges.stop_all();canvas.stop_all();solid.invalidate()

classes=(CARD_OT_make,CARD_OT_center_cuts,edges.CARD_OT_resize,edges.CARD_OT_edges,*canvas.classes,*fold.classes,stockpicker.CARD_OT_stock,*assembly.classes)

def register():
    P.register()
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.VIEW3D_PT_tools_active.prepend(left_bar)
    bpy.types.VIEW3D_MT_object.append(origin_menu)
    bpy.app.handlers.load_pre.append(shutdown)
    solid.register()

def unregister():
    shutdown();solid.unregister()
    if shutdown in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(shutdown)
    bpy.types.VIEW3D_MT_object.remove(origin_menu)
    bpy.types.VIEW3D_PT_tools_active.remove(left_bar)
    for cls in reversed(classes):bpy.utils.unregister_class(cls)
    P.unregister()
