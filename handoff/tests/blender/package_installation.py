"""Install a real ZIP into private Blender scripts; reload saved OCA settings.

HANDOFF_ZIP and all BLENDER_USER_* directories must refer to external fixture
paths. Neither the production installation nor preferences are written.
"""
import importlib,json,os,runpy,sys,traceback
from pathlib import Path
import bpy,addon_utils

def run():
    archive=Path(os.environ['HANDOFF_ZIP']).resolve()
    scripts=Path(os.environ['BLENDER_USER_SCRIPTS']).resolve()
    assert scripts.is_relative_to(Path(os.environ['HANDOFF_TEST_OUTPUT']).resolve())
    assert 'handoff' not in sys.modules
    result=bpy.ops.preferences.addon_install(filepath=str(archive),overwrite=False)
    assert result=={'FINISHED'},result
    addon=addon_utils.enable('handoff',default_set=False,persistent=False)
    assert addon is not None
    package=Path(addon.__file__).resolve().parent
    assert package.is_relative_to(scripts),package
    tree=bpy.data.node_groups.new('Saved OCA settings','CompositorNodeTree');tree.use_fake_user=True
    node=tree.nodes.new('CompositorNodeOutputFile');item=node.blend_artwork_exports.add()
    item.format='OCA';item.oca_scale=50;item.oca_padding=4;item.trim_empty_pixels=False
    item.oca_keep_png=True;item.oca_ignore_hidden_layers=True;item.oca_half_float=True
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);saved=out/'saved-settings.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(saved),copy=True)
    bpy.ops.wm.open_mainfile(filepath=str(saved),load_ui=False,use_scripts=False)
    item=bpy.data.node_groups['Saved OCA settings'].nodes[0].blend_artwork_exports[0]
    assert item.oca_scale==50 and item.oca_padding==4 and not item.trim_empty_pixels
    assert item.oca_keep_png and item.oca_ignore_hidden_layers and item.oca_half_float
    module='handoff.images.pillow' if (package/'images/pillow.py').exists() else 'handoff.pillow_loader'
    pillow=importlib.import_module(module);pillow.ensure_pillow()
    assert 'cp313' in pillow.select_wheel().name
    assert (package/'vendor/fonts/Bfont-Regular.otf').is_file()
    handlers=('render_init','render_pre','render_post','render_complete','render_cancel','load_post')
    for name in handlers:
        assert len([f for f in getattr(bpy.app.handlers,name) if f.__module__=='handoff'])==1
    # End the saved-project check before constructing a new render fixture.
    # Two unrelated default-named File Output nodes make legacy retry ambiguous.
    bpy.data.node_groups.remove(bpy.data.node_groups['Saved OCA settings'])
    addon_utils.disable('handoff',default_set=False)
    report=dict(archive=str(archive),installed_package=str(package),pillow=True,saved_settings=True,handlers_unique=True)
    (out/'installation.json').write_text(json.dumps(report,indent=2))
    os.environ['HANDOFF_TEST_PACKAGE']=str(package)
    if module=='handoff.pillow_loader':
        script=package/'development/test_oca_controls_blender.py'
    else:
        script=Path(__file__).with_name('oca_animation.py')
    runpy.run_path(str(script),run_name='handoff_install_fixture')['run']()
    print('PACKAGE_INSTALLATION_PASS',flush=True)

if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();raise
