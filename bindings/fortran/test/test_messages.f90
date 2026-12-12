!----------------------------------------------------------------------------!--
!  test_messages.f90 -- build every XC-Messages type, save, and round-trip.    !
!                                                                               !
!  Reference values mirror test/xcheck.py field-for-field; the Python harness   !
!  byte-compares out/ft_<Type>.bin against protoc-serialized references and     !
!  re-parses them, so byte identity here implies full field equality.           !
!                                                                               !
!  SPDX-License-Identifier: BSD-3-Clause                                        !
!----------------------------------------------------------------------------!--
program test_messages
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_messages                       ! facade: whole schema in one use
    implicit none

    integer :: failures = 0
    integer :: ierr

    call build_vector_types(ierr)
    call build_spatial_types(ierr)
    call build_meta_types(ierr)
    call build_concept_types(ierr)
    call roundtrip_checks()

    if (failures == 0) then
        print *, "test_messages: ALL PASS"
    else
        print *, "test_messages: ", failures, "FAILURES"
        stop 1
    end if

contains

    subroutine check(name, cond)
        character(len=*), intent(in) :: name
        logical, intent(in) :: cond
        if (.not. cond) then
            failures = failures + 1
            print *, "FAIL: ", trim(name)
        end if
    end subroutine check

    ! ======================================================================
    !  vector.proto types
    ! ======================================================================
    subroutine build_vector_types(ierr)
        integer :: ierr
        type(Revision) :: rev
        type(Extrema) :: ex, ex2
        type(Vector32) :: v32
        type(Vector64) :: v64
        type(SparseMatrix) :: sm
        type(Rule) :: rl
        type(Record64) :: rec
        type(Vector64) :: d1
        type(SparseMatrix) :: m1
        type(UIndices) :: ui
        type(Elements) :: el
        type(File) :: f
        type(DirentNode) :: dn, sub, sub2

        ! Revision
        rev%major_rev = 4_int64
        rev%minor_rev = 13_int64
        call revision_save("out/ft_Revision.bin", rev, ierr)
        call check("Revision save", ierr == 0)

        ! Extrema
        ex%dims = 3
        allocate(ex%min(3)); ex%min = [-10.5_real64, -20.25_real64, 0.0_real64]
        allocate(ex%max(3)); ex%max = [10.5_real64, 20.25_real64, 100.0_real64]
        ex%is_set = .true.
        ex%coordinate_space = 2
        call extrema_save("out/ft_Extrema.bin", ex, ierr)
        call check("Extrema save", ierr == 0)

        ! Vector32
        v32%name = "Velocity"
        v32%components = 3
        v32%interleaved = .true.
        v32%revision%major_rev = 1_int64
        v32%revision%minor_rev = 2_int64
        v32%units = "m/s"
        v32%comment = "client-side FP32 velocity"
        v32%offset = 7_int64
        allocate(v32%values(4)); v32%values = [1.5_real32, -2.5_real32, 0.5_real32, 3.25_real32]
        allocate(v32%size_hint(2)); v32%size_hint = [16_int32, 32_int32]
        call vector32_save("out/ft_Vector32.bin", v32, ierr)
        call check("Vector32 save", ierr == 0)

        ! Vector64
        v64%name = "Position"
        v64%components = 3
        v64%interleaved = .true.
        v64%revision%major_rev = 4_int64
        v64%revision%minor_rev = 13_int64
        v64%units = "m"
        v64%comment = "nodal positions, interleaved xyz"
        v64%offset = 2_int64**33
        allocate(v64%values(6))
        v64%values = [1.5_real64, -2.25_real64, 0.0_real64, 3.141592653589793_real64, &
                      1.0e-300_real64, huge(1.0_real64)]
        allocate(v64%size_hint(3)); v64%size_hint = [1024_int32, 4096_int32, 65536_int32]
        call vector64_save("out/ft_Vector64.bin", v64, ierr)
        call check("Vector64 save", ierr == 0)

        ! SparseMatrix
        sm%name = "stiffness"
        allocate(sm%size_hint(2)); sm%size_hint = [100_int32, 100_int32]
        allocate(sm%indices(4))
        sm%indices = [0_int32, 5_int32, 7_int32, 2147483647_int32]  ! matches py 2**31-1
        allocate(sm%values(4)); sm%values = [1.0_real64, -4.0_real64, 8.25_real64, 0.125_real64]
        ex2%dims = 2
        allocate(ex2%min(2)); ex2%min = [0.0_real64, 0.0_real64]
        allocate(ex2%max(2)); ex2%max = [1.0_real64, 1.0_real64]
        ex2%is_set = .true.
        sm%bounds = ex2
        call sparsematrix_save("out/ft_SparseMatrix.bin", sm, ierr)
        call check("SparseMatrix save", ierr == 0)

        ! Rule
        rl%pk = "temperature|cell"
        rl%op = 3
        rl%value = -273.15_real64
        allocate(rl%algorithms(2))
        rl%algorithms(1)%s = "set_uniform"
        rl%algorithms(2)%s = "relax"
        allocate(rl%failed_nodes(3))
        rl%failed_nodes = [3_int32, 17_int32, -1_int32]       ! last: uint32 max bits
        allocate(rl%failed_values(2)); rl%failed_values = [0.5_real64, -0.5_real64]
        call rule_save("out/ft_Rule.bin", rl, ierr)
        call check("Rule save", ierr == 0)

        ! Record64 (repeated Rule / Vector64 / SparseMatrix + embedded Revision)
        rec%name = "physics"
        rec%owner = "solver"
        rec%revision%major_rev = 2_int64
        rec%length_units = 2
        block
            type(Rule) :: req
            req%pk = "pressure|face"
            req%op = 1
            req%value = 101325.0_real64
            call rule_append(rec%requirements, req)
        end block
        d1%name = "density"
        d1%components = 1
        d1%units = "kg/m^3"
        allocate(d1%values(2)); d1%values = [1.225_real64, 1.225_real64]
        call vector64_append(rec%data, d1)
        m1%name = "coupling"
        allocate(m1%indices(2)); m1%indices = [0_int32, 1_int32]
        allocate(m1%values(2)); m1%values = [2.0_real64, -2.0_real64]
        call sparsematrix_append(rec%matrix, m1)
        call record64_save("out/ft_Record64.bin", rec, ierr)
        call check("Record64 save", ierr == 0)

        ! UIndices
        ui%name = "node_map"
        ui%components = 1
        ui%interleaved = .false.
        ui%revision%major_rev = 9_int64
        ui%offset = 2_int64**32
        allocate(ui%values(4))
        ui%values = [0_int32, 1_int32, 2147483647_int32, -1_int32]   ! last: uint32 max bits
        call uindices_save("out/ft_UIndices.bin", ui, ierr)
        call check("UIndices save", ierr == 0)

        ! Elements (all six packed arrays; signed + unsigned extremes)
        allocate(el%element_indices(4)); el%element_indices = [0_int32, 1_int32, 2_int32, 1000_int32]
        allocate(el%element_types(4));   el%element_types   = [5_int32, 5_int32, 9_int32, 12_int32]
        allocate(el%element_ids(4))
        el%element_ids = [-1_int32, 0_int32, 7_int32, 2147483647_int32]
        allocate(el%node_indices(8))
        el%node_indices = [0_int32, 1_int32, 2_int32, 3_int32, 4_int32, 5_int32, 6_int32, 7_int32]
        allocate(el%element_centers(8))
        el%element_centers = [0.5_real64, 0.5_real64, 0.5_real64, 1.5_real64, &
                              0.5_real64, 0.5_real64, 2.5_real64, 0.5_real64]
        allocate(el%element_measures(3)); el%element_measures = [0.3_real64, 0.4_real64, 0.5_real64]
        call elements_save("out/ft_Elements.bin", el, ierr)
        call check("Elements save", ierr == 0)

        ! File (binary payload with null/high bytes)
        f%name = "symbol.svg"
        f%payload = achar(0) // achar(255) // achar(128) // "ABC" // achar(127) // achar(1)
        f%is_local = .true.
        f%is_exported = .false.
        f%time_created = 2_int64**40
        f%time_modified = 2_int64**40 + 12345_int64
        call file_save("out/ft_File.bin", f, ierr)
        call check("File save", ierr == 0)

        ! DirentNode (recursive pointer arrays; append copies by value, so
        ! build each subtree completely before appending it upward)
        dn%dirname = "/geometry"
        allocate(dn%files(2))
        dn%files(1)%s = "mesh.xcg"
        dn%files(2)%s = "bounds.json"
        sub2%dirname = "deep"
        allocate(sub2%files(1))
        sub2%files(1)%s = "x.bin"
        call direntnode_append_ptr(sub%subdirs, sub2)
        sub%dirname = "patches"
        allocate(sub%files(1))
        sub%files(1)%s = "surface_0.xcg"
        call direntnode_append_ptr(dn%subdirs, sub)
        call direntnode_save("out/ft_DirentNode.bin", dn, ierr)
        call check("DirentNode save", ierr == 0)
    end subroutine build_vector_types

    ! ======================================================================
    !  spatial.proto types
    ! ======================================================================
    subroutine build_spatial_types(ierr)
        integer :: ierr
        type(Shape) :: sh, dep
        type(Zone) :: z
        type(GridControl) :: gc
        type(MeshControl) :: mc
        type(TreeControl) :: tc
        type(Topology) :: top
        type(SparseMatrix) :: smat

        ! Shape (recursive dependencies)
        sh%opcode = 7
        sh%element_index = 42
        sh%value = -1.75_real64
        dep%opcode = 2
        dep%value = 0.5_real64
        call shape_append_ptr(sh%dependencies, dep)
        dep%opcode = 3
        dep%value = 0.0_real64                  ! Python dep2 leaves value default
        call shape_append_ptr(sh%dependencies, dep)
        call shape_save("out/ft_Shape.bin", sh, ierr)
        call check("Shape save", ierr == 0)

        ! Zone
        z%name = "inlet"
        z%id = -5
        z%dimensionality = 2
        z%revision%major_rev = 1_int64
        allocate(z%elements(4))
        z%elements = [0_int32, 1_int32, 2_int32, -1_int32]      ! last: uint32 max bits
        z%element_count = 4
        z%comments = "boundary patch"
        z%info = "velocity inlet"
        z%resource_name = "res/inlet"
        z%bounds%dims = 3
        allocate(z%bounds%min(3)); z%bounds%min = [0.0_real64, 0.0_real64, 0.0_real64]
        allocate(z%bounds%max(3)); z%bounds%max = [1.0_real64, 2.0_real64, 3.0_real64]
        z%bounds%is_set = .true.
        allocate(z%terminal_coord(3))
        z%terminal_coord = [0.25_real32, 0.75_real32, 0.5_real32]
        call zone_save("out/ft_Zone.bin", z, ierr)
        call check("Zone save", ierr == 0)

        ! GridControl
        gc%basis = 1
        allocate(gc%size(3));    gc%size    = [10_int32, 20_int32, 30_int32]
        allocate(gc%spacing(3)); gc%spacing = [0.1_real64, 0.2_real64, 0.3_real64]
        allocate(gc%grading(3)); gc%grading = [1.0_real64, 1.1_real64, -1.2_real64]
        gc%length_units = 2
        gc%target_n = 2_int64**35
        gc%bounds%dims = 3
        allocate(gc%bounds%min(3)); gc%bounds%min = [-1.0_real64, -1.0_real64, -1.0_real64]
        gc%bounds%is_set = .true.
        allocate(gc%symmetries(3)); gc%symmetries = [.true., .false., .true.]
        gc%interior = .true.
        gc%exterior = .false.
        gc%shell = .true.
        call gridcontrol_save("out/ft_GridControl.bin", gc, ierr)
        call check("GridControl save", ierr == 0)

        ! MeshControl
        mc%target_n = 2_int64**34
        mc%max_iterations = 100
        mc%size_ratio = 1.2_real64
        mc%size_decay = 0.95_real64
        mc%size_exponent = 1.0_real64
        mc%curv_ratio = 1.1_real64
        mc%curv_decay = 0.9_real64
        mc%curv_exponent = 2.0_real64
        mc%node_radius = 0.01_real64
        mc%bounds%dims = 3
        allocate(mc%bounds%max(3)); mc%bounds%max = [10.0_real64, 10.0_real64, 10.0_real64]
        mc%bounds%is_set = .true.
        mc%length_units = 2
        mc%interior = .true.; mc%exterior = .true.; mc%shell = .false.
        mc%equalize = .true.; mc%smooth = .false.
        mc%include_background = .true.
        mc%keep_existing_points = .false.
        mc%auto_fit_domain = .true.
        mc%boundary_layer_thickness = 0.05_real64
        allocate(mc%symmetries(2)); mc%symmetries = [.false., .true.]
        mc%background_n = 2_int64**33
        call meshcontrol_save("out/ft_MeshControl.bin", mc, ierr)
        call check("MeshControl save", ierr == 0)

        ! TreeControl
        tc%min_depth = 1
        tc%max_depth = 8
        tc%max_size = 2_int64**40
        tc%ref_dimensionality = 3
        tc%length_units = 2
        tc%bounds%dims = 3
        tc%bounds%is_set = .true.
        call treecontrol_save("out/ft_TreeControl.bin", tc, ierr)
        call check("TreeControl save", ierr == 0)

        ! Topology (embedded Elements x4, Shape, Record64, repeated SparseMatrix, controls)
        top%name = "wing"
        top%type = 1
        top%ndim = 3
        top%basis = 0
        top%filename = "wing.xcg"
        top%revision%major_rev = 3_int64
        top%revision%minor_rev = 1_int64
        top%info = "m"
        allocate(top%nodes%element_indices(4)); top%nodes%element_indices = [0_int32, 1_int32, 2_int32, 3_int32]
        allocate(top%nodes%node_indices(4));    top%nodes%node_indices    = [10_int32, 20_int32, 30_int32, 40_int32]
        allocate(top%nodes%element_centers(6))
        top%nodes%element_centers = [0.0_real64, 0.0_real64, 0.0_real64, 1.0_real64, 1.0_real64, 1.0_real64]
        allocate(top%edges%element_indices(2)); top%edges%element_indices = [0_int32, 1_int32]
        allocate(top%edges%element_types(2));   top%edges%element_types   = [1_int32, 1_int32]
        allocate(top%faces%element_indices(3)); top%faces%element_indices = [0_int32, 1_int32, 2_int32]
        allocate(top%faces%element_types(3));   top%faces%element_types   = [3_int32, 3_int32, 3_int32]
        allocate(top%faces%node_indices(9))
        top%faces%node_indices = [0_int32, 1_int32, 2_int32, 1_int32, 2_int32, 3_int32, 2_int32, 3_int32, 0_int32]
        allocate(top%cells%element_indices(1)); top%cells%element_indices = [0_int32]
        allocate(top%cells%element_types(1));   top%cells%element_types   = [5_int32]
        allocate(top%cells%node_indices(4))
        top%cells%node_indices = [0_int32, 1_int32, 2_int32, 3_int32]
        top%implicit_shape%opcode = 7
        top%implicit_shape%value = 2.5_real64
        dep%opcode = 1
        dep%value = -0.5_real64
        call shape_append_ptr(top%implicit_shape%dependencies, dep)
        top%data%name = "topo_data"
        block
            type(Vector64) :: dv
            dv%name = "curvature"
            allocate(dv%values(2)); dv%values = [0.1_real64, 0.2_real64]
            call vector64_append(top%data%data, dv)
        end block
        smat%name = "adj"
        allocate(smat%indices(2)); smat%indices = [0_int32, 1_int32]
        allocate(smat%values(2)); smat%values = [1.0_real64, 2.0_real64]
        call sparsematrix_append(top%sparse_data, smat)
        top%grid_control%basis = 1
        allocate(top%grid_control%size(3)); top%grid_control%size = [5_int32, 5_int32, 5_int32]
        top%mesh_control%target_n = 1000_int64
        top%tree_control%max_depth = 4
        call topology_save("out/ft_Topology.bin", top, ierr)
        call check("Topology save", ierr == 0)
    end subroutine build_spatial_types

    ! ======================================================================
    !  meta.proto types
    ! ======================================================================
    subroutine build_meta_types(ierr)
        integer :: ierr
        type(GraphicsControl) :: gctl
        type(Representation) :: rep
        type(Visual) :: vis, med
        type(Meta) :: mt
        type(SliceControl) :: sc
        type(CameraControl) :: cam
        integer :: i

        ! GraphicsControl
        gctl%mode = 2
        gctl%style = 15                         ! 0xF | 0x3 bitfield
        allocate(gctl%color(3)); gctl%color = [0.25_real32, 0.5_real32, 1.0_real32]
        gctl%alpha = 0.75_real32
        gctl%point_width = 2.0_real32
        gctl%line_width = 1.5_real32
        gctl%visible = .true.
        call graphicscontrol_save("out/ft_GraphicsControl.bin", gctl, ierr)
        call check("GraphicsControl save", ierr == 0)

        ! Representation
        rep%property_key = "pressure|cell"
        rep%color_map = 5
        rep%component = 0
        rep%auto_range = .true.
        rep%use_default_key = .false.
        rep%color_out_of_range = .true.
        rep%use_magnitude = .false.
        rep%displacement_multiplier = 1.25_real32
        allocate(rep%range(2)); rep%range = [0.0_real32, 101325.0_real32]
        call representation_save("out/ft_Representation.bin", rep, ierr)
        call check("Representation save", ierr == 0)

        ! Visual (embedded Zone/GraphicsControl/Representation + repeated Vector32)
        vis%region%name = "surface_0"
        vis%region%id = 0
        vis%region%dimensionality = 2
        vis%control%mode = 0
        allocate(vis%control%color(3)); vis%control%color = [1.0_real32, 0.0_real32, 0.0_real32]
        vis%control%alpha = 1.0_real32
        vis%control%visible = .true.
        vis%representation%property_key = "displacement"
        vis%representation%component = 2
        allocate(vis%points(4));    vis%points    = [0_int32, 1_int32, 2_int32, 3_int32]
        allocate(vis%lines(4));     vis%lines     = [0_int32, 1_int32, 1_int32, 2_int32]
        allocate(vis%triangles(6)); vis%triangles = [0_int32, 1_int32, 2_int32, 2_int32, 3_int32, 0_int32]
        allocate(vis%indices_per_element(2)); vis%indices_per_element = [3_int32, 3_int32]
        allocate(vis%elements_to_indices(2)); vis%elements_to_indices = [0_int32, 3_int32]
        allocate(vis%indices_to_elements(4)); vis%indices_to_elements = [0_int32, 0_int32, 1_int32, 1_int32]
        block
            type(Vector32) :: ex32
            ex32%name = "displacement"
            ex32%components = 3
            allocate(ex32%values(3)); ex32%values = [0.1_real32, 0.2_real32, 0.3_real32]
            call vector32_append(vis%extras, ex32)
        end block
        call visual_save("out/ft_Visual.bin", vis, ierr)
        call check("Visual save", ierr == 0)

        ! Meta (the kitchen sink: int64 negatives, packed i64/i32, embedded Visual, ...)
        mt%name = "wing_system"
        mt%uid = -987654321_int64
        mt%directory = "/systems/wing"
        mt%symbol = "wing.svg"
        mt%owner = "graham"
        mt%comments = "validation case"
        mt%series = "s1"
        mt%sys_info = "linux-x64"
        mt%geom_info = "tet10"
        mt%parent = 42_int64
        mt%created = 1700000000_int64
        mt%saved = 1700000001_int64
        mt%modified = 1700000002_int64
        mt%iteration = 2_int64**50
        mt%save_interval = 100_int64
        mt%enabled = .true.
        mt%locked = .false.
        mt%auto_save = .true.
        mt%lightweight = .false.
        mt%revision%major_rev = 1_int64
        mt%version%major_rev = 2_int64
        mt%version%minor_rev = 5_int64
        mt%bounds%dims = 3
        allocate(mt%bounds%min(3)); mt%bounds%min = [-1.0_real64, -1.0_real64, -1.0_real64]
        allocate(mt%bounds%max(3)); mt%bounds%max = [1.0_real64, 1.0_real64, 1.0_real64]
        mt%bounds%is_set = .true.
        mt%url = "https://xplicitcomputing.com"
        mt%appearance%mode = 2
        allocate(mt%appearance%color(3)); mt%appearance%color = [0.5_real32, 0.5_real32, 0.5_real32]
        mt%appearance%alpha = 0.9_real32
        allocate(mt%children(3));  mt%children  = [101_int64, 102_int64, -1_int64]
        allocate(mt%groups(3));    mt%groups    = [-1_int32, 0_int32, 3_int32]
        allocate(mt%loops(2));     mt%loops     = [0_int32, 1_int32]
        allocate(mt%surfaces(3));  mt%surfaces  = [0_int32, 1_int32, 2_int32]
        allocate(mt%volumes(1));   mt%volumes   = [0_int32]
        allocate(mt%global_transform(16))
        do i = 1, 16
            mt%global_transform(i) = real(i - 1, real64) * 0.5_real64
        end do
        allocate(mt%global_rate(16));    mt%global_rate    = 0.0_real64
        allocate(mt%global_accel(16))
        mt%global_accel = 0.0_real64
        mt%global_accel(1) = 9.81_real64
        allocate(mt%properties(2))
        mt%properties(1)%s = "pressure|cell"
        mt%properties(2)%s = "temperature|cell"
        med%region%name = "vol_0"
        med%region%id = 0
        med%region%dimensionality = 3
        med%control%visible = .true.
        med%representation%property_key = "pressure|cell"
        allocate(med%triangles(3)); med%triangles = [0_int32, 1_int32, 2_int32]
        call visual_append(mt%media, med)
        allocate(mt%symbol_transform(4))
        mt%symbol_transform = [1.0_real32, 0.0_real32, 0.0_real32, 0.0_real32]
        mt%length_units = 2
        mt%geometric_length_units = 2
        call meta_save("out/ft_Meta.bin", mt, ierr)
        call check("Meta save", ierr == 0)

        ! SliceControl
        sc%name = "midspan"
        allocate(sc%center(3)); sc%center = [0.5_real64, 0.5_real64, 0.5_real64]
        allocate(sc%normal(3)); sc%normal = [0.0_real64, 1.0_real64, 0.0_real64]
        sc%intersect = .true.
        sc%negative = .false.
        sc%positive = .true.
        call slicecontrol_save("out/ft_SliceControl.bin", sc, ierr)
        call check("SliceControl save", ierr == 0)

        ! CameraControl
        allocate(cam%subject(3)); cam%subject = [0.0_real32, 0.0_real32, 0.0_real32]
        allocate(cam%offset(3));  cam%offset  = [1.0_real32, 2.0_real32, 3.0_real32]
        allocate(cam%angle(3));   cam%angle   = [0.5_real32, 0.25_real32, 0.125_real32]
        cam%scene_time = 1.5_real32
        cam%magnification = 2.0_real32
        cam%time_constant = 0.1_real32
        cam%pan_sensitivity = 1.0_real32
        cam%rotation_sensitivity = 0.5_real32
        cam%zoom_sensitivity = 0.25_real32
        cam%znear = 0.01_real32
        cam%zfar = 1000.0_real32
        cam%aov = 0.7853981633974483_real32
        allocate(cam%resolution(2)); cam%resolution = [1920_int32, 1080_int32]
        cam%perspective = .true.
        cam%smooth = .true.
        cam%orbit = .false.
        cam%follow = .true.
        call cameracontrol_save("out/ft_CameraControl.bin", cam, ierr)
        call check("CameraControl save", ierr == 0)
    end subroutine build_meta_types

    ! ======================================================================
    !  concept.proto types
    ! ======================================================================
    subroutine build_concept_types(ierr)
        integer :: ierr
        type(Variables) :: var
        type(Function) :: fn
        type(Command) :: cmd, bcmd, acmd
        type(Script) :: scr
        type(Command) :: seq
        type(Model) :: mod, subm
        type(Coupling) :: cp
        type(System) :: syst
        type(Script) :: s1, s2
        type(Coupling) :: c1
        type(Model) :: m1
        type(Command) :: cond
        type(Vector64) :: pcv
        type(Record64) :: rcd
        integer :: i

        ! Variables (negative packed int32, bools, doubles, strings)
        allocate(var%int_names(2))
        var%int_names(1)%s = "mesh_dim"
        var%int_names(2)%s = "max_iter"
        allocate(var%int_values(2)); var%int_values = [3_int32, -7_int32]
        allocate(var%int_descriptions(2))
        var%int_descriptions(1)%s = "dimensionality"
        var%int_descriptions(2)%s = "iterations"
        allocate(var%bool_names(1));  var%bool_names(1)%s = "turbulence"
        allocate(var%bool_values(2)); var%bool_values = [.true., .false.]
        allocate(var%bool_descriptions(1)); var%bool_descriptions(1)%s = "enable turbulence model"
        allocate(var%double_names(1)); var%double_names(1)%s = "reynolds"
        allocate(var%double_values(2)); var%double_values = [1.0e6_real64, -2.5_real64]
        allocate(var%double_descriptions(2))
        var%double_descriptions(1)%s = "Re"
        var%double_descriptions(2)%s = "negative check"
        allocate(var%string_names(1)); var%string_names(1)%s = "fluid"
        allocate(var%string_values(1)); var%string_values(1)%s = "air"
        allocate(var%string_descriptions(1)); var%string_descriptions(1)%s = "working fluid"
        call variables_save("out/ft_Variables.bin", var, ierr)
        call check("Variables save", ierr == 0)

        ! Function
        fn%name = "advection"
        allocate(fn%argument_types(2))
        fn%argument_types(1)%s = "scalar"; fn%argument_types(2)%s = "vector"
        allocate(fn%argument_descriptions(2))
        fn%argument_descriptions(1)%s = "field"; fn%argument_descriptions(2)%s = "velocity"
        allocate(fn%inputs(2))
        fn%inputs(1)%s = "u|cell"; fn%inputs(2)%s = "v|cell"
        allocate(fn%outputs(1)); fn%outputs(1)%s = "w|cell"
        allocate(fn%constants(1)); fn%constants(1)%s = "rho"
        allocate(fn%to_be_defined(1)); fn%to_be_defined(1)%s = "cfl"
        block
            type(Vector64) :: coeff
            coeff%name = "coeff"
            allocate(coeff%values(2)); coeff%values = [0.5_real64, -0.5_real64]
            call vector64_append(fn%data, coeff)
        end block
        fn%cpu_capable = .true.
        fn%gpu_capable = .true.
        fn%include_as_preprocessor = .false.
        fn%omit_from_main_loop = .true.
        fn%include_as_postprocessor = .false.
        fn%mutually_exclusive = .true.
        fn%only_once = .false.
        fn%push_front = .true.
        fn%dont_flatten = .false.
        allocate(fn%optional_types(1)); fn%optional_types(1)%s = "tensor"
        allocate(fn%optional_descriptions(1)); fn%optional_descriptions(1)%s = "stress tensor"
        call function_save("out/ft_Function.bin", fn, ierr)
        call check("Function save", ierr == 0)

        ! Command (recursive before/after via pointer arrays)
        cmd%function%name = "solve"
        cmd%function%cpu_capable = .true.
        cmd%args_are_set = .true.
        cmd%is_ready = .false.
        cmd%exec_count = 2_int64**36
        cmd%simd_size = 8_int64
        cmd%version = 3_int64
        cmd%id = -555_int64
        cmd%n_kernel = 2_int64**32
        cmd%progress = 0.42_real32
        cmd%msg = "running"
        cmd%data%name = "cmd_data"
        block
            type(Vector64) :: cv
            allocate(cv%values(1)); cv%values = [1.0_real64]
            call vector64_append(cmd%data%data, cv)
        end block
        bcmd%function%name = "init"
        bcmd%is_ready = .true.
        call command_append_ptr(cmd%before, bcmd)
        acmd%function%name = "finalize"
        call command_append_ptr(cmd%after, acmd)
        cmd%region_type = 2
        cmd%region_id = -9
        call command_save("out/ft_Command.bin", cmd, ierr)
        call check("Command save", ierr == 0)

        ! Script (recursive singular before/after pointers)
        scr%name = "solver"
        scr%msg = "main solver script"
        scr%source_code = "# generated" // new_line("a") // "solve()" // new_line("a")
        scr%uid = -777_int64
        scr%device = 1
        scr%status = 2
        scr%order = 0
        scr%progress = 0.5_real32
        allocate(scr%variables%int_names(1)); scr%variables%int_names(1)%s = "dt"
        allocate(scr%variables%double_values(1)); scr%variables%double_values = [0.001_real64]
        seq%function%name = "step"
        seq%exec_count = 10_int64
        call command_append(scr%sequence, seq)
        allocate(scr%before)
        scr%before%name = "pre"
        allocate(scr%after)
        scr%after%name = "post"
        call script_save("out/ft_Script.bin", scr, ierr)
        call check("Script save", ierr == 0)

        ! Model (recursive sub_models)
        mod%name = "incompressible"
        allocate(mod%dofs(4))
        mod%dofs(1)%s = "u"; mod%dofs(2)%s = "v"; mod%dofs(3)%s = "w"; mod%dofs(4)%s = "p"
        allocate(mod%algorithms(2))
        mod%algorithms(1)%s = "advection"; mod%algorithms(2)%s = "diffusion"
        allocate(mod%available_outputs(1)); mod%available_outputs(1)%s = "pressure|cell"
        allocate(mod%extra_properties(1)); mod%extra_properties(1)%s = "mach"
        allocate(mod%compatible_conditions(2))
        mod%compatible_conditions(1)%s = "inlet"; mod%compatible_conditions(2)%s = "outlet"
        subm%name = "turulence"
        allocate(subm%dofs(2))
        subm%dofs(1)%s = "k"; subm%dofs(2)%s = "epsilon"
        call model_append_ptr(mod%sub_models, subm)
        rcd%name = "defaults"
        block
            type(Vector64) :: mv
            allocate(mv%values(2)); mv%values = [1.0_real64, 2.0_real64]
            call vector64_append(rcd%data, mv)
        end block
        mod%default_data = rcd
        block
            type(Rule) :: rl, mx
            rl%pk = "pressure|cell"
            rl%op = 1
            allocate(rl%algorithms(1)); rl%algorithms(1)%s = "solve_p"
            call rule_append(mod%rules, rl)
            mx%pk = "turb"
            mx%op = 2
            call rule_append(mod%mutex_stack, mx)
        end block
        block
            type(SparseMatrix) :: mk
            mk%name = "markov"
            allocate(mk%indices(2)); mk%indices = [0_int32, 1_int32]
            allocate(mk%values(2)); mk%values = [0.5_real64, -0.5_real64]
            mod%markov_matrix = mk
        end block
        call model_save("out/ft_Model.bin", mod, ierr)
        call check("Model save", ierr == 0)

        ! Coupling
        cp%source_system = "fluid"
        cp%target_system = "structure"
        cp%source_uid = -111_int64
        cp%target_uid = 222_int64
        cp%source_region%name = "fsi_surface"
        cp%source_region%id = -3
        cp%source_region%dimensionality = 2
        cp%target_region%name = "struct_surface"
        cp%target_region%id = 4
        cp%sampling_mode = 5
        cp%name = "fsi_link"
        allocate(cp%dofs(2))
        cp%dofs(1)%s = "displacement"; cp%dofs(2)%s = "force"
        cp%representation%property_key = "displacement"
        cp%representation%component = 0
        cp%enabled = .true.
        cp%forward = .true.
        cp%reverse = .false.
        call coupling_save("out/ft_Coupling.bin", cp, ierr)
        call check("Coupling save", ierr == 0)

        ! System (the full object-oriented assembly)
        syst%meta%name = "full_system"
        syst%meta%uid = 2_int64**40
        syst%meta%owner = "protoai"
        syst%meta%enabled = .true.
        s1%name = "main"
        s1%progress = 1.0_real32
        call script_append(syst%script, s1)
        s2%name = "post"
        s2%status = 3
        call script_append(syst%script, s2)
        allocate(syst%local_transform(16))
        do i = 1, 16
            syst%local_transform(i) = real(i - 1, real64)
        end do
        allocate(syst%local_rate(16)); syst%local_rate = 0.1_real64
        allocate(syst%local_accel(16)); syst%local_accel = 0.0_real64
        allocate(syst%children(2))
        syst%children(1)%s = "child_a"; syst%children(2)%s = "child_b"
        allocate(syst%referenced_files(1)); syst%referenced_files(1)%s = "geom.xcg"
        block
            type(File) :: ef
            ef%name = "doc.txt"
            ef%payload = "hello"
            call file_append(syst%embedded_files, ef)
        end block
        allocate(syst%notes(2))
        syst%notes(1)%s = "note one"; syst%notes(2)%s = "note two"
        c1%name = "link1"
        c1%enabled = .true.
        call coupling_append(syst%couplings, c1)
        m1%name = "model1"
        allocate(m1%dofs(1)); m1%dofs(1)%s = "p"
        call model_append(syst%models, m1)
        pcv%name = ""                          ! keep Record64 minimal but non-empty via data
        allocate(pcv%values(2)); pcv%values = [9.81_real64, 273.15_real64]
        syst%physical_constants%name = "constants"
        call vector64_append(syst%physical_constants%data, pcv)
        cond%function%name = "constraint"
        cond%region_id = -1
        call command_append(syst%conditions, cond)
        call system_save("out/ft_System.bin", syst, ierr)
        call check("System save", ierr == 0)
    end subroutine build_concept_types

    ! ======================================================================
    !  round-trip spot checks (reload + distinctive-field assertions)
    ! ======================================================================
    subroutine roundtrip_checks()
        type(Vector64) :: v64, back
        type(Elements) :: el, eback
        type(DirentNode) :: dn, dback
        type(Zone) :: z, zback
        type(Meta) :: mt, mback
        type(Script) :: scr, sback
        type(System) :: syst, sysback
        type(File) :: f, fback
        integer :: ierr

        ! Vector64 full round trip
        v64%name = "Position"
        v64%components = 3
        v64%interleaved = .true.
        v64%revision%major_rev = 4_int64
        v64%units = "m"
        v64%offset = 2_int64**33
        allocate(v64%values(3)); v64%values = [1.5_real64, -2.25_real64, 0.0_real64]
        allocate(v64%size_hint(2)); v64%size_hint = [7_int32, 8_int32]
        call vector64_save("out/rt_vector64.bin", v64, ierr)
        call check("rt: save ok", ierr == 0)
        call vector64_load("out/rt_vector64.bin", back, ierr)
        call check("rt: load ok", ierr == 0)
        call check("rt: name", allocated(back%name) .and. back%name == "Position")
        call check("rt: components", back%components == 3)
        call check("rt: interleaved", back%interleaved)
        call check("rt: revision", back%revision%major_rev == 4_int64)
        call check("rt: units", allocated(back%units) .and. back%units == "m")
        call check("rt: offset", back%offset == 2_int64**33)
        call check("rt: values", allocated(back%values) .and. size(back%values) == 3 .and. &
            all(abs(back%values - v64%values) < 1.0e-15_real64))
        call check("rt: size_hint", allocated(back%size_hint) .and. &
            all(back%size_hint == [7_int32, 8_int32]))

        ! Elements round trip (signed/unsigned extremes)
        allocate(el%element_ids(3)); el%element_ids = [-1_int32, 0_int32, 2147483647_int32]
        allocate(el%node_indices(2)); el%node_indices = [5_int32, -1_int32]
        call elements_save("out/rt_elements.bin", el, ierr)
        call elements_load("out/rt_elements.bin", eback, ierr)
        call check("rt: element_ids", allocated(eback%element_ids) .and. &
            all(eback%element_ids == [-1_int32, 0_int32, 2147483647_int32]))
        call check("rt: node_indices uint32-max bits", allocated(eback%node_indices) .and. &
            eback%node_indices(2) == -1_int32)

        ! DirentNode recursion round trip
        dn%dirname = "/root"
        allocate(dn%files(1)); dn%files(1)%s = "a.txt"
        block
            type(DirentNode) :: sub
            sub%dirname = "sub"
            call direntnode_append_ptr(dn%subdirs, sub)
        end block
        call direntnode_save("out/rt_dirent.bin", dn, ierr)
        call direntnode_load("out/rt_dirent.bin", dback, ierr)
        call check("rt: dirent dirname", allocated(dback%dirname) .and. dback%dirname == "/root")
        call check("rt: dirent files", allocated(dback%files) .and. dback%files(1)%s == "a.txt")
        call check("rt: dirent recursion", associated(dback%subdirs) .and. &
            size(dback%subdirs) == 1 .and. dback%subdirs(1)%dirname == "sub")

        ! Zone (negative int32 id, packed floats)
        z%name = "outlet"
        z%id = -5
        allocate(z%terminal_coord(2)); z%terminal_coord = [0.1_real32, 0.9_real32]
        call zone_save("out/rt_zone.bin", z, ierr)
        call zone_load("out/rt_zone.bin", zback, ierr)
        call check("rt: zone id", zback%id == -5)
        call check("rt: zone terminal_coord", allocated(zback%terminal_coord) .and. &
            abs(zback%terminal_coord(1) - 0.1_real32) < 1.0e-7_real32)

        ! Meta (negative int64 uid, packed i64 children)
        mt%name = "sys"
        mt%uid = -987654321_int64
        allocate(mt%children(2)); mt%children = [101_int64, -1_int64]
        call meta_save("out/rt_meta.bin", mt, ierr)
        call meta_load("out/rt_meta.bin", mback, ierr)
        call check("rt: meta uid", mback%uid == -987654321_int64)
        call check("rt: meta children", allocated(mback%children) .and. &
            all(mback%children == [101_int64, -1_int64]))

        ! Script recursion (singular pointers)
        scr%name = "s"
        allocate(scr%before)
        scr%before%name = "pre"
        call script_save("out/rt_script.bin", scr, ierr)
        call script_load("out/rt_script.bin", sback, ierr)
        call check("rt: script before", associated(sback%before) .and. &
            allocated(sback%before%name) .and. sback%before%name == "pre")

        ! System assembly round trip
        syst%meta%name = "full"
        syst%meta%uid = 2_int64**40
        block
            type(Script) :: sc1
            sc1%name = "main"
            call script_append(syst%script, sc1)
        end block
        allocate(syst%local_transform(4)); syst%local_transform = [1.0_real64, 2.0_real64, 3.0_real64, 4.0_real64]
        call system_save("out/rt_system.bin", syst, ierr)
        call system_load("out/rt_system.bin", sysback, ierr)
        call check("rt: system meta name", allocated(sysback%meta%name) .and. sysback%meta%name == "full")
        call check("rt: system meta uid", sysback%meta%uid == 2_int64**40)
        call check("rt: system script", allocated(sysback%script) .and. &
            size(sysback%script) == 1 .and. sysback%script(1)%name == "main")
        call check("rt: system transform", allocated(sysback%local_transform) .and. &
            all(abs(sysback%local_transform - [1.0_real64, 2.0_real64, 3.0_real64, 4.0_real64]) < 1.0e-15_real64))

        ! File binary payload round trip (null + high bytes)
        f%name = "bin"
        f%payload = achar(0) // achar(255) // achar(128) // "ABC" // achar(127) // achar(1)
        call file_save("out/rt_file.bin", f, ierr)
        call file_load("out/rt_file.bin", fback, ierr)
        call check("rt: file payload bytes", allocated(fback%payload) .and. &
            len(fback%payload) == 8 .and. &
            fback%payload == achar(0) // achar(255) // achar(128) // "ABC" // achar(127) // achar(1))
    end subroutine roundtrip_checks

end program test_messages
