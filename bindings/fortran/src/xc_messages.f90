!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: vector.proto, spatial.proto, meta.proto, concept.proto !
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--
module xc_messages
! ---------------------------------------------------------------------------
!  XC-Messages Fortran bindings -- single-entry facade.
!
!  'use xc_messages' brings the whole schema into scope: every message type,
!  its accessors (encode/parse/clear/is_empty/append), and the generic
!  file-and-wire entry points xc_save / xc_load dispatched by message type.
! ---------------------------------------------------------------------------
    use xc_wire
    use xc_vector
    use xc_spatial
    use xc_meta
    use xc_concept
    implicit none

    public :: xc_save, xc_load

    interface xc_save
        module procedurefile_save, direntnode_save, revision_save, extrema_save, &
    vector32_save, vector64_save, sparsematrix_save, rule_save, record64_save, &
    uindices_save, elements_save, shape_save, zone_save, gridcontrol_save, &
    meshcontrol_save, treecontrol_save, topology_save, graphicscontrol_save, &
    representation_save, visual_save, meta_save, slicecontrol_save, cameracontrol_save, &
    variables_save, function_save, command_save, script_save, model_save, coupling_save, &
    system_save
    end interface xc_save

    interface xc_load
        module procedurefile_load, direntnode_load, revision_load, extrema_load, &
    vector32_load, vector64_load, sparsematrix_load, rule_load, record64_load, &
    uindices_load, elements_load, shape_load, zone_load, gridcontrol_load, &
    meshcontrol_load, treecontrol_load, topology_load, graphicscontrol_load, &
    representation_load, visual_load, meta_load, slicecontrol_load, cameracontrol_load, &
    variables_load, function_load, command_load, script_load, model_load, coupling_load, &
    system_load
    end interface xc_load

end module xc_messages
