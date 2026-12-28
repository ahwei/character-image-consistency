#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path
from character_image.body import make_blueprint
from character_image.camera import POSE_VIEWS, VIEWERS
from character_image.common import load_json
from character_image.group import GROUP_ASPECTS, GROUP_FRAMING, GROUP_STAGES, make_group_sketch, prepare_group
from character_image.jobs import FINAL_ASPECTS, KINDS, ROLES, SHOTS, init_workspace, prepare, register
from character_image.poses import POSE_CATEGORIES, list_poses
from character_image.sketches import make_pose_sheet, make_pose_sketch, make_pose_views

def main(argv=None):
    p=argparse.ArgumentParser(description='Portable character image workflow: geometry, ordered image jobs, and asset archive.\nPython 3.10+ / Pillow. Does not call a remote image model.\n')
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('init',help='Create project directories'); q.add_argument('workspace')
    q=sub.add_parser('blueprint',help='Generate schematic front/side/back PNG + metadata'); q.add_argument('--spec',required=True); q.add_argument('--out',required=True)
    q=sub.add_parser('prepare',help='Build ordered model-agnostic image-generation job JSON'); q.add_argument('--stage',choices=(*ROLES,*GROUP_STAGES),required=True); q.add_argument('--image',action='append',required=True); q.add_argument('--out',required=True)
    for opt in ('body-label','outfit-details','face-details','scene'): q.add_argument('--'+opt,default='')
    q.add_argument('--props',default='',help='Describe props, the holding hand, height, and contact for pose, fuse, or final')
    q.add_argument('--style',choices=('keep','photoreal'),help='Face or final style: follow the face source or face card, or render photoreal (default: face keep, final photoreal)')
    q.add_argument('--hair',default='',help='Replace the face hairstyle; keep hair color and only explicitly named hair accessories')
    q.add_argument('--aspect',choices=FINAL_ASPECTS,help='Final output aspect ratio (default: the pose preset aspect or 2:3); only supported for the final stage')
    q.add_argument('--shot',choices=SHOTS,help='Final framing: full body, medium (mid-thigh up) or close (chest up); the fused card still sets the pose (default: full)')
    q.add_argument('--pose-preset',default='',help='Built-in pose ID for pose, fuse, or final; use the same ID in all three stages')
    q.add_argument('--camera-sketch',help='Original pose sketch PNG carrying the camera for fuse or final; requires --pose-preset')
    q.add_argument('--group-sketch',help='Group sketch PNG for group-final')
    q.add_argument('--dress',default='',help='group-final: comma-separated ids of up to 4 people to dress in this picture')
    q.add_argument('--done',default='',help='group-final: comma-separated ids already dressed in image 1, the previous picture')
    q.add_argument('--group-image',help='group-final with --done: the group mannequin picture used in the first pass')
    q.add_argument('--person-notes',action='append',help='Group stages: id=text with details for one person (repeatable)')
    q=sub.add_parser('render',help='Optionally render a prepared job with an API or CLI backend'); q.add_argument('--job',required=True); q.add_argument('--out',required=True); q.add_argument('--backend',choices=('openrouter','openai','gemini','codex','agy'),required=True)
    q.add_argument('--model'); q.add_argument('--env-file'); q.add_argument('--timeout',type=float,help='Request timeout in seconds (API: 300, CLI: 900)')
    q = sub.add_parser('poses', help='List built-in pose presets')
    q.add_argument('--category', action='append', choices=POSE_CATEGORIES, help='Filter by category (repeatable)')
    q.add_argument('--contacts', action='store_true', help='Show the lowest point of each body group in cm')
    q=sub.add_parser('pose-sketch',help='Draw a built-in pose as a skeleton sketch PNG + metadata'); q.add_argument('--preset',required=True); q.add_argument('--spec'); q.add_argument('--out',required=True)
    q.add_argument('--camera',help='Comma-separated yaw,pitch,roll,distance,lens,target key=value overrides; distance enables perspective')
    q.add_argument('--viewer',choices=VIEWERS,help='Player viewpoint derived from eye height and horizontal target distance')
    q.add_argument('--viewer-distance',type=float,help='Horizontal distance from the target in cm')
    q.add_argument('--viewer-yaw',type=float,help='Viewer yaw in degrees (default: preset yaw)')
    q.add_argument('--eye-height',type=float,help='Override viewer eye height in cm above the floor')
    q.add_argument('--grid',action='store_true',help='Also write a human-only floor-grid preview')
    q.add_argument('--light',help='World-fixed key light: yaw=-180..180,elevation=1..90; requires perspective')
    q=sub.add_parser('group-sketch',help='Place 2 to 16 built-in poses in one scene and draw the layout PNG + metadata')
    q.add_argument('--person',action='append',required=True,help='id=,preset=,x= plus optional y=,z=,turn=,spec= (repeatable). x is cm to the right, y is cm above the floor for a step, z is cm towards the camera, turn is degrees towards screen right (default: the preset view)')
    q.add_argument('--aspect',choices=GROUP_ASPECTS,default='3:2'); q.add_argument('--shot',choices=GROUP_FRAMING,default='full'); q.add_argument('--out',required=True)
    q.add_argument('--camera',help='Comma-separated yaw,pitch,roll,distance,lens,target key=value overrides (default: pitch=4,distance=420,lens=50,target=chest)')
    q=sub.add_parser('pose-views',help='Render perspective views and a labelled contact sheet')
    q.add_argument('--preset',required=True); q.add_argument('--spec'); q.add_argument('--out-dir',required=True)
    q.add_argument('--view',action='append',choices=POSE_VIEWS,help='Select a view (repeatable; default: all four)')
    q.add_argument('--light',help='World-fixed key light: yaw=-180..180,elevation=1..90')
    q = sub.add_parser('pose-sheet', help='Render a labelled catalogue of built-in poses')
    q.add_argument('--category', action='append', choices=POSE_CATEGORIES, help='Filter by category (repeatable)')
    q.add_argument('--preset', action='append', help='Filter by pose ID (repeatable)')
    q.add_argument('--spec', help='Body spec JSON')
    q.add_argument('--out', required=True, help='New PNG or JPEG output path')
    q=sub.add_parser('register',help='Archive model output as a new versioned asset ID'); q.add_argument('--workspace',required=True); q.add_argument('--kind',choices=KINDS,required=True); q.add_argument('--id',required=True); q.add_argument('--file',required=True); q.add_argument('--job')
    a=p.parse_args(argv)
    try:
        if a.command=='init': result=init_workspace(a.workspace)
        elif a.command=='blueprint': result=make_blueprint(load_json(a.spec),a.out)
        elif a.command=='group-sketch': result=make_group_sketch(a.person,a.out,a.aspect,a.shot,a.camera)
        elif a.command=='prepare' and a.stage in GROUP_STAGES:
            unused=[k for k in ('body_label','outfit_details','face_details','props','hair','aspect','shot','pose_preset','camera_sketch') if getattr(a,k)]
            if unused: raise ValueError('Not supported for group stages: '+', '.join('--'+k.replace('_','-') for k in unused)+'; use --person-notes or redraw the group sketch')
            prepare_group(a.stage,a.image,a.out,a.group_sketch,a.person_notes,a.scene,a.style,a.dress,a.done,a.group_image); result=Path(a.out)
        elif a.command=='prepare':
            if a.group_sketch or a.person_notes or a.dress or a.done or a.group_image: raise ValueError('--group-sketch, --group-image, --person-notes, --dress and --done are only supported for the group stages')
            prepare(a.stage,a.image,a.out,a.body_label,a.outfit_details,a.face_details,a.scene,a.props,a.style,a.hair,a.aspect,a.pose_preset,a.camera_sketch,a.shot); result=Path(a.out)
        elif a.command=='render': from character_image.backends import render; return render(a)
        elif a.command == 'poses': result = list_poses(a.category, a.contacts)
        elif a.command=='pose-sketch':
            result=make_pose_sketch(a.preset,a.out,load_json(a.spec) if a.spec else None,a.camera,a.viewer,a.viewer_distance,a.viewer_yaw,a.eye_height,a.grid,light=a.light)
        elif a.command=='pose-views': result=make_pose_views(a.preset,a.out_dir,load_json(a.spec) if a.spec else None,a.view,light=a.light)
        elif a.command == 'pose-sheet':
            result = make_pose_sheet(a.out, a.category, a.preset, load_json(a.spec) if a.spec else None)
        else: result=register(a.workspace,a.kind,a.id,a.file,a.job)
        print(result)
    except (OSError,ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
        print(f'Error: {exc}',file=sys.stderr); return 2
    return 0

if __name__=='__main__': raise SystemExit(main())
