# limn dock sim: the head, a tool and one holder as a physical model, to say which docking motions hold and
# drop tools, and why. Geometry from the Fusion STEP (exported by fc_export.py), physics in MuJoCo.
#
#   frames     the STEP frame, the dock frame the sim works in, a holder's calibration
#   parts      the exported meshes, placed in the dock frame
#   features   what the geometry decides, measured from the meshes: coupling, pogo pins, key cam, pin and
#              slot, the holder's U, the switches (-> build/dock/features.json)
#   params     the model card: every number that isn't geometry, with where it comes from (params.toml)
#   model      the MuJoCo model of one case (a tool, a holder, the offsets)
#   forces     what MuJoCo doesn't do by itself: the key's cam, magnets
#   motion     Klipper-like moves and K's strokes, from a sequence's steps
#   sequences  the dock flows: the old macro, today's macro, the ext, and the proposed one
#   run        one case through one sequence -> a trace and an outcome
#   atlas      many cases, in parallel -> a table of outcomes and margins
#   report     plots and tables for the lab notes
