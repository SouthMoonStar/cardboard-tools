# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.types import Operator
from bpy.app.handlers import persistent
from mathutils import Vector
from . import sheet as S,edges,window as canvas,solid,fold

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
    bl_description='设置纸板尺寸、表观密度和波浪数，确认后添加纸板'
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
    self.layout.separator(factor=.55)

@persistent
def shutdown(*_):
    fold.stop_all();edges.stop_all();canvas.stop_all();solid.invalidate()

classes=(CARD_OT_make,edges.CARD_OT_resize,edges.CARD_OT_edges,*canvas.classes,*fold.classes)

def register():
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.VIEW3D_PT_tools_active.prepend(left_bar)
    bpy.app.handlers.load_pre.append(shutdown)
    solid.register()

def unregister():
    shutdown();solid.unregister()
    if shutdown in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(shutdown)
    bpy.types.VIEW3D_PT_tools_active.remove(left_bar)
    for cls in reversed(classes):bpy.utils.unregister_class(cls)
