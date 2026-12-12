!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: spatial.proto                                 !
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--

module xc_spatial
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_wire
    use xc_vector
    implicit none
    private

    public :: Shape, Zone, GridControl, MeshControl, TreeControl, Topology
    public :: shape_clear, shape_is_empty, shape_append, shape_encode, shape_parse, shape_save, &
    shape_load, shape_append_ptr, zone_clear, zone_is_empty, zone_append, zone_encode, &
    zone_parse, zone_save, zone_load, gridcontrol_clear, gridcontrol_is_empty, &
    gridcontrol_append, gridcontrol_encode, gridcontrol_parse, gridcontrol_save, &
    gridcontrol_load, meshcontrol_clear, meshcontrol_is_empty, meshcontrol_append, &
    meshcontrol_encode, meshcontrol_parse, meshcontrol_save, meshcontrol_load, treecontrol_clear, &
    treecontrol_is_empty, treecontrol_append, treecontrol_encode, treecontrol_parse, &
    treecontrol_save, treecontrol_load, topology_clear, topology_is_empty, topology_append, &
    topology_encode, topology_parse, topology_save, topology_load

! ------------------------------------------------------------------
!  message types (field layout mirrors the proto definition)
! ------------------------------------------------------------------
    type, public :: Shape
        type(Shape), pointer :: dependencies(:) => null()  ! repeated Shape
        integer(int32) :: opcode = 0
        integer(int32) :: element_index = 0
        real(real64) :: value = 0.0_real64
    end type Shape

    type, public :: Zone
        character(len=:), allocatable :: name
        integer(int32) :: id = 0
        integer(int32) :: dimensionality = 0
        type(Revision) :: revision  ! embedded Revision
        integer(int32), allocatable :: elements(:)
        integer(int32) :: element_count = 0
        character(len=:), allocatable :: comments
        character(len=:), allocatable :: info
        character(len=:), allocatable :: resource_name
        type(Extrema) :: bounds  ! embedded Extrema
        real(real32), allocatable :: terminal_coord(:)
    end type Zone

    type, public :: GridControl
        integer(int32) :: basis = 0
        integer(int32), allocatable :: size(:)
        real(real64), allocatable :: spacing(:)
        real(real64), allocatable :: grading(:)
        integer(int32) :: length_units = 0
        integer(int64) :: target_n = 0_int64
        type(Extrema) :: bounds  ! embedded Extrema
        logical, allocatable :: symmetries(:)
        logical :: interior = .false.
        logical :: exterior = .false.
        logical :: shell = .false.
    end type GridControl

    type, public :: MeshControl
        integer(int64) :: target_n = 0_int64
        integer(int32) :: max_iterations = 0
        real(real64) :: size_ratio = 0.0_real64
        real(real64) :: size_decay = 0.0_real64
        real(real64) :: size_exponent = 0.0_real64
        real(real64) :: curv_ratio = 0.0_real64
        real(real64) :: curv_decay = 0.0_real64
        real(real64) :: curv_exponent = 0.0_real64
        real(real64) :: node_radius = 0.0_real64
        type(Extrema) :: bounds  ! embedded Extrema
        integer(int32) :: length_units = 0
        logical :: interior = .false.
        logical :: exterior = .false.
        logical :: shell = .false.
        logical :: equalize = .false.
        logical :: smooth = .false.
        logical :: include_background = .false.
        logical :: keep_existing_points = .false.
        logical :: auto_fit_domain = .false.
        real(real64) :: boundary_layer_thickness = 0.0_real64
        logical, allocatable :: symmetries(:)
        integer(int64) :: background_n = 0_int64
    end type MeshControl

    type, public :: TreeControl
        integer(int32) :: min_depth = 0
        integer(int32) :: max_depth = 0
        integer(int64) :: max_size = 0_int64
        integer(int32) :: ref_dimensionality = 0
        integer(int32) :: length_units = 0
        type(Extrema) :: bounds  ! embedded Extrema
    end type TreeControl

    type, public :: Topology
        character(len=:), allocatable :: name
        integer(int32) :: type = 0
        integer(int32) :: ndim = 0
        integer(int32) :: basis = 0
        character(len=:), allocatable :: filename
        type(Revision) :: revision  ! embedded Revision
        character(len=:), allocatable :: info
        type(Elements) :: nodes  ! embedded Elements
        type(Elements) :: edges  ! embedded Elements
        type(Elements) :: faces  ! embedded Elements
        type(Elements) :: cells  ! embedded Elements
        type(Shape) :: implicit_shape  ! embedded Shape
        type(Record64) :: data  ! embedded Record64
        type(SparseMatrix), allocatable :: sparse_data(:)  ! repeated SparseMatrix
        type(GridControl) :: grid_control  ! embedded GridControl
        type(MeshControl) :: mesh_control  ! embedded MeshControl
        type(TreeControl) :: tree_control  ! embedded TreeControl
    end type Topology

    contains

! ------------------------------------------------------------------
!  accessors: clear / is_empty / append / encode / parse / save / load
! ------------------------------------------------------------------
! ---- Shape (field numbers per spatial.proto) ----

    subroutine shape_clear(msg)
        type(Shape), intent(inout) :: msg
        if (associated(msg%dependencies)) deallocate(msg%dependencies)
        msg%opcode = 0
        msg%element_index = 0
        msg%value = 0.0_real64
    end subroutine shape_clear


    logical pure function shape_is_empty(msg) result(empty)
        type(Shape), intent(in) :: msg
        empty = .true.
        if (associated(msg%dependencies)) then
            empty = .false.
            return
        end if
        if (msg%opcode /= 0) then
            empty = .false.
            return
        end if
        if (msg%element_index /= 0) then
            empty = .false.
            return
        end if
        if (msg%value /= 0.0_real64) then
            empty = .false.
            return
        end if
    end function shape_is_empty


    subroutine shape_append(arr, elem)
        type(Shape), allocatable, intent(inout) :: arr(:)
        type(Shape), intent(in) :: elem
        type(Shape), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine shape_append


    subroutine shape_append_ptr(arr, elem)
        type(Shape), pointer :: arr(:)
        type(Shape), intent(in) :: elem
        type(Shape), pointer :: grown(:)
        integer :: m, i
        m = 0
        if (associated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) then
            do i = 1, m
                grown(i) = arr(i)
            end do
        end if
        grown(m + 1) = elem
        arr => grown
    end subroutine shape_append_ptr


    recursive subroutine shape_encode(msg, buf)
        type(Shape), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_dependencies
        n_dependencies = 0
        if (associated(msg%dependencies)) n_dependencies = size(msg%dependencies)
        if (associated(msg%dependencies)) then
            do i = 1, n_dependencies
                call xc_buf_reset(sb)
                call shape_encode(msg%dependencies(i), sb)
                call xc_put_msg_field(buf, 1, sb)
            end do
        end if
        call xc_put_u32_field(buf, 2, msg%opcode)
        call xc_put_u32_field(buf, 3, msg%element_index)
        call xc_put_f64_field(buf, 4, msg%value)
    end subroutine shape_encode


    recursive subroutine shape_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Shape), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! dependencies : repeated Shape
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Shape) :: elem
                        logical :: oko
                        call shape_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call shape_append_ptr(msg%dependencies, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (2)  ! opcode : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%opcode, ok2)
            case (3)  ! element_index : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%element_index, ok2)
            case (4)  ! value : double
                call xc_take_f64(bytes, p, hi, wt, msg%value, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine shape_parse


    subroutine shape_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Shape), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call shape_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine shape_save

    subroutine shape_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Shape), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call shape_clear(msg)
        if (buf%n > 0) then
            call shape_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine shape_load

! ---- Zone (field numbers per spatial.proto) ----

    subroutine zone_clear(msg)
        type(Zone), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%id = 0
        msg%dimensionality = 0
        call revision_clear(msg%revision)
        if (allocated(msg%elements)) deallocate(msg%elements)
        msg%element_count = 0
        if (allocated(msg%comments)) deallocate(msg%comments)
        if (allocated(msg%info)) deallocate(msg%info)
        if (allocated(msg%resource_name)) deallocate(msg%resource_name)
        call extrema_clear(msg%bounds)
        if (allocated(msg%terminal_coord)) deallocate(msg%terminal_coord)
    end subroutine zone_clear


    logical pure function zone_is_empty(msg) result(empty)
        type(Zone), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%id /= 0) then
            empty = .false.
            return
        end if
        if (msg%dimensionality /= 0) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (allocated(msg%elements)) then
            if (size(msg%elements) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%element_count /= 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%comments) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%info) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%resource_name) > 0) then
            empty = .false.
            return
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
        if (allocated(msg%terminal_coord)) then
            if (size(msg%terminal_coord) > 0) then
                empty = .false.
                return
            end if
        end if
    end function zone_is_empty


    subroutine zone_append(arr, elem)
        type(Zone), allocatable, intent(inout) :: arr(:)
        type(Zone), intent(in) :: elem
        type(Zone), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine zone_append


    subroutine zone_encode(msg, buf)
        type(Zone), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_i32_field(buf, 2, msg%id)
        call xc_put_u32_field(buf, 3, msg%dimensionality)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 4, sb)
        end if
        if (allocated(msg%elements)) call xc_put_packed_u32_field(buf, 5, msg%elements)
        call xc_put_u32_field(buf, 6, msg%element_count)
        call xc_put_str_field(buf, 7, msg%comments)
        call xc_put_str_field(buf, 8, msg%info)
        call xc_put_str_field(buf, 9, msg%resource_name)
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        if (allocated(msg%terminal_coord)) call xc_put_packed_f32_field(buf, 11, msg%terminal_coord)
    end subroutine zone_encode


    subroutine zone_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Zone), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! name : string
                call xc_take_str(bytes, p, hi, wt, msg%name, ok2)
            case (2)  ! id : int32
                call xc_take_i32(bytes, p, hi, wt, msg%id, ok2)
            case (3)  ! dimensionality : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%dimensionality, ok2)
            case (4)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (5)  ! elements : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%elements, ok2)
            case (6)  ! element_count : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%element_count, ok2)
            case (7)  ! comments : string
                call xc_take_str(bytes, p, hi, wt, msg%comments, ok2)
            case (8)  ! info : string
                call xc_take_str(bytes, p, hi, wt, msg%info, ok2)
            case (9)  ! resource_name : string
                call xc_take_str(bytes, p, hi, wt, msg%resource_name, ok2)
            case (10)  ! bounds : Extrema
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call extrema_parse(bytes, tlo, thi, msg%bounds, ok2)
            case (11)  ! terminal_coord : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%terminal_coord, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine zone_parse


    subroutine zone_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Zone), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call zone_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine zone_save

    subroutine zone_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Zone), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call zone_clear(msg)
        if (buf%n > 0) then
            call zone_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine zone_load

! ---- GridControl (field numbers per spatial.proto) ----

    subroutine gridcontrol_clear(msg)
        type(GridControl), intent(inout) :: msg
        msg%basis = 0
        if (allocated(msg%size)) deallocate(msg%size)
        if (allocated(msg%spacing)) deallocate(msg%spacing)
        if (allocated(msg%grading)) deallocate(msg%grading)
        msg%length_units = 0
        msg%target_n = 0_int64
        call extrema_clear(msg%bounds)
        if (allocated(msg%symmetries)) deallocate(msg%symmetries)
        msg%interior = .false.
        msg%exterior = .false.
        msg%shell = .false.
    end subroutine gridcontrol_clear


    logical pure function gridcontrol_is_empty(msg) result(empty)
        type(GridControl), intent(in) :: msg
        empty = .true.
        if (msg%basis /= 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%size)) then
            if (size(msg%size) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%spacing)) then
            if (size(msg%spacing) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%grading)) then
            if (size(msg%grading) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%length_units /= 0) then
            empty = .false.
            return
        end if
        if (msg%target_n /= 0_int64) then
            empty = .false.
            return
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
        if (allocated(msg%symmetries)) then
            if (size(msg%symmetries) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%interior) then
            empty = .false.
            return
        end if
        if (msg%exterior) then
            empty = .false.
            return
        end if
        if (msg%shell) then
            empty = .false.
            return
        end if
    end function gridcontrol_is_empty


    subroutine gridcontrol_append(arr, elem)
        type(GridControl), allocatable, intent(inout) :: arr(:)
        type(GridControl), intent(in) :: elem
        type(GridControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine gridcontrol_append


    subroutine gridcontrol_encode(msg, buf)
        type(GridControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_u32_field(buf, 1, msg%basis)
        if (allocated(msg%size)) call xc_put_packed_u32_field(buf, 2, msg%size)
        if (allocated(msg%spacing)) call xc_put_packed_f64_field(buf, 3, msg%spacing)
        if (allocated(msg%grading)) call xc_put_packed_f64_field(buf, 4, msg%grading)
        call xc_put_u32_field(buf, 8, msg%length_units)
        call xc_put_u64_field(buf, 9, msg%target_n)
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        if (allocated(msg%symmetries)) call xc_put_packed_bool_field(buf, 11, msg%symmetries)
        call xc_put_bool_field(buf, 12, msg%interior)
        call xc_put_bool_field(buf, 13, msg%exterior)
        call xc_put_bool_field(buf, 14, msg%shell)
    end subroutine gridcontrol_encode


    subroutine gridcontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(GridControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! basis : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%basis, ok2)
            case (2)  ! size : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%size, ok2)
            case (3)  ! spacing : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%spacing, ok2)
            case (4)  ! grading : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%grading, ok2)
            case (8)  ! length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%length_units, ok2)
            case (9)  ! target_n : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%target_n, ok2)
            case (10)  ! bounds : Extrema
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call extrema_parse(bytes, tlo, thi, msg%bounds, ok2)
            case (11)  ! symmetries : bool
                call xc_take_packed_bool(bytes, p, hi, wt, msg%symmetries, ok2)
            case (12)  ! interior : bool
                call xc_take_bool(bytes, p, hi, wt, msg%interior, ok2)
            case (13)  ! exterior : bool
                call xc_take_bool(bytes, p, hi, wt, msg%exterior, ok2)
            case (14)  ! shell : bool
                call xc_take_bool(bytes, p, hi, wt, msg%shell, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine gridcontrol_parse


    subroutine gridcontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(GridControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call gridcontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine gridcontrol_save

    subroutine gridcontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(GridControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call gridcontrol_clear(msg)
        if (buf%n > 0) then
            call gridcontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine gridcontrol_load

! ---- MeshControl (field numbers per spatial.proto) ----

    subroutine meshcontrol_clear(msg)
        type(MeshControl), intent(inout) :: msg
        msg%target_n = 0_int64
        msg%max_iterations = 0
        msg%size_ratio = 0.0_real64
        msg%size_decay = 0.0_real64
        msg%size_exponent = 0.0_real64
        msg%curv_ratio = 0.0_real64
        msg%curv_decay = 0.0_real64
        msg%curv_exponent = 0.0_real64
        msg%node_radius = 0.0_real64
        call extrema_clear(msg%bounds)
        msg%length_units = 0
        msg%interior = .false.
        msg%exterior = .false.
        msg%shell = .false.
        msg%equalize = .false.
        msg%smooth = .false.
        msg%include_background = .false.
        msg%keep_existing_points = .false.
        msg%auto_fit_domain = .false.
        msg%boundary_layer_thickness = 0.0_real64
        if (allocated(msg%symmetries)) deallocate(msg%symmetries)
        msg%background_n = 0_int64
    end subroutine meshcontrol_clear


    logical pure function meshcontrol_is_empty(msg) result(empty)
        type(MeshControl), intent(in) :: msg
        empty = .true.
        if (msg%target_n /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%max_iterations /= 0) then
            empty = .false.
            return
        end if
        if (msg%size_ratio /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%size_decay /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%size_exponent /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%curv_ratio /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%curv_decay /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%curv_exponent /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (msg%node_radius /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
        if (msg%length_units /= 0) then
            empty = .false.
            return
        end if
        if (msg%interior) then
            empty = .false.
            return
        end if
        if (msg%exterior) then
            empty = .false.
            return
        end if
        if (msg%shell) then
            empty = .false.
            return
        end if
        if (msg%equalize) then
            empty = .false.
            return
        end if
        if (msg%smooth) then
            empty = .false.
            return
        end if
        if (msg%include_background) then
            empty = .false.
            return
        end if
        if (msg%keep_existing_points) then
            empty = .false.
            return
        end if
        if (msg%auto_fit_domain) then
            empty = .false.
            return
        end if
        if (msg%boundary_layer_thickness /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (allocated(msg%symmetries)) then
            if (size(msg%symmetries) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%background_n /= 0_int64) then
            empty = .false.
            return
        end if
    end function meshcontrol_is_empty


    subroutine meshcontrol_append(arr, elem)
        type(MeshControl), allocatable, intent(inout) :: arr(:)
        type(MeshControl), intent(in) :: elem
        type(MeshControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine meshcontrol_append


    subroutine meshcontrol_encode(msg, buf)
        type(MeshControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_u64_field(buf, 1, msg%target_n)
        call xc_put_u32_field(buf, 2, msg%max_iterations)
        call xc_put_f64_field(buf, 3, msg%size_ratio)
        call xc_put_f64_field(buf, 4, msg%size_decay)
        call xc_put_f64_field(buf, 5, msg%size_exponent)
        call xc_put_f64_field(buf, 6, msg%curv_ratio)
        call xc_put_f64_field(buf, 7, msg%curv_decay)
        call xc_put_f64_field(buf, 8, msg%curv_exponent)
        call xc_put_f64_field(buf, 9, msg%node_radius)
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        call xc_put_u32_field(buf, 11, msg%length_units)
        call xc_put_bool_field(buf, 12, msg%interior)
        call xc_put_bool_field(buf, 13, msg%exterior)
        call xc_put_bool_field(buf, 14, msg%shell)
        call xc_put_bool_field(buf, 15, msg%equalize)
        call xc_put_bool_field(buf, 16, msg%smooth)
        call xc_put_bool_field(buf, 18, msg%include_background)
        call xc_put_bool_field(buf, 19, msg%keep_existing_points)
        call xc_put_bool_field(buf, 20, msg%auto_fit_domain)
        call xc_put_f64_field(buf, 23, msg%boundary_layer_thickness)
        if (allocated(msg%symmetries)) call xc_put_packed_bool_field(buf, 24, msg%symmetries)
        call xc_put_u64_field(buf, 30, msg%background_n)
    end subroutine meshcontrol_encode


    subroutine meshcontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(MeshControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! target_n : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%target_n, ok2)
            case (2)  ! max_iterations : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%max_iterations, ok2)
            case (3)  ! size_ratio : double
                call xc_take_f64(bytes, p, hi, wt, msg%size_ratio, ok2)
            case (4)  ! size_decay : double
                call xc_take_f64(bytes, p, hi, wt, msg%size_decay, ok2)
            case (5)  ! size_exponent : double
                call xc_take_f64(bytes, p, hi, wt, msg%size_exponent, ok2)
            case (6)  ! curv_ratio : double
                call xc_take_f64(bytes, p, hi, wt, msg%curv_ratio, ok2)
            case (7)  ! curv_decay : double
                call xc_take_f64(bytes, p, hi, wt, msg%curv_decay, ok2)
            case (8)  ! curv_exponent : double
                call xc_take_f64(bytes, p, hi, wt, msg%curv_exponent, ok2)
            case (9)  ! node_radius : double
                call xc_take_f64(bytes, p, hi, wt, msg%node_radius, ok2)
            case (10)  ! bounds : Extrema
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call extrema_parse(bytes, tlo, thi, msg%bounds, ok2)
            case (11)  ! length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%length_units, ok2)
            case (12)  ! interior : bool
                call xc_take_bool(bytes, p, hi, wt, msg%interior, ok2)
            case (13)  ! exterior : bool
                call xc_take_bool(bytes, p, hi, wt, msg%exterior, ok2)
            case (14)  ! shell : bool
                call xc_take_bool(bytes, p, hi, wt, msg%shell, ok2)
            case (15)  ! equalize : bool
                call xc_take_bool(bytes, p, hi, wt, msg%equalize, ok2)
            case (16)  ! smooth : bool
                call xc_take_bool(bytes, p, hi, wt, msg%smooth, ok2)
            case (18)  ! include_background : bool
                call xc_take_bool(bytes, p, hi, wt, msg%include_background, ok2)
            case (19)  ! keep_existing_points : bool
                call xc_take_bool(bytes, p, hi, wt, msg%keep_existing_points, ok2)
            case (20)  ! auto_fit_domain : bool
                call xc_take_bool(bytes, p, hi, wt, msg%auto_fit_domain, ok2)
            case (23)  ! boundary_layer_thickness : double
                call xc_take_f64(bytes, p, hi, wt, msg%boundary_layer_thickness, ok2)
            case (24)  ! symmetries : bool
                call xc_take_packed_bool(bytes, p, hi, wt, msg%symmetries, ok2)
            case (30)  ! background_n : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%background_n, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine meshcontrol_parse


    subroutine meshcontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(MeshControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call meshcontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine meshcontrol_save

    subroutine meshcontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(MeshControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call meshcontrol_clear(msg)
        if (buf%n > 0) then
            call meshcontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine meshcontrol_load

! ---- TreeControl (field numbers per spatial.proto) ----

    subroutine treecontrol_clear(msg)
        type(TreeControl), intent(inout) :: msg
        msg%min_depth = 0
        msg%max_depth = 0
        msg%max_size = 0_int64
        msg%ref_dimensionality = 0
        msg%length_units = 0
        call extrema_clear(msg%bounds)
    end subroutine treecontrol_clear


    logical pure function treecontrol_is_empty(msg) result(empty)
        type(TreeControl), intent(in) :: msg
        empty = .true.
        if (msg%min_depth /= 0) then
            empty = .false.
            return
        end if
        if (msg%max_depth /= 0) then
            empty = .false.
            return
        end if
        if (msg%max_size /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%ref_dimensionality /= 0) then
            empty = .false.
            return
        end if
        if (msg%length_units /= 0) then
            empty = .false.
            return
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
    end function treecontrol_is_empty


    subroutine treecontrol_append(arr, elem)
        type(TreeControl), allocatable, intent(inout) :: arr(:)
        type(TreeControl), intent(in) :: elem
        type(TreeControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine treecontrol_append


    subroutine treecontrol_encode(msg, buf)
        type(TreeControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_u32_field(buf, 1, msg%min_depth)
        call xc_put_u32_field(buf, 2, msg%max_depth)
        call xc_put_u64_field(buf, 3, msg%max_size)
        call xc_put_u32_field(buf, 7, msg%ref_dimensionality)
        call xc_put_u32_field(buf, 8, msg%length_units)
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
    end subroutine treecontrol_encode


    subroutine treecontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(TreeControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! min_depth : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%min_depth, ok2)
            case (2)  ! max_depth : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%max_depth, ok2)
            case (3)  ! max_size : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%max_size, ok2)
            case (7)  ! ref_dimensionality : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%ref_dimensionality, ok2)
            case (8)  ! length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%length_units, ok2)
            case (10)  ! bounds : Extrema
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call extrema_parse(bytes, tlo, thi, msg%bounds, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine treecontrol_parse


    subroutine treecontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(TreeControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call treecontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine treecontrol_save

    subroutine treecontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(TreeControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call treecontrol_clear(msg)
        if (buf%n > 0) then
            call treecontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine treecontrol_load

! ---- Topology (field numbers per spatial.proto) ----

    subroutine topology_clear(msg)
        type(Topology), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%type = 0
        msg%ndim = 0
        msg%basis = 0
        if (allocated(msg%filename)) deallocate(msg%filename)
        call revision_clear(msg%revision)
        if (allocated(msg%info)) deallocate(msg%info)
        call elements_clear(msg%nodes)
        call elements_clear(msg%edges)
        call elements_clear(msg%faces)
        call elements_clear(msg%cells)
        call shape_clear(msg%implicit_shape)
        call record64_clear(msg%data)
        if (allocated(msg%sparse_data)) deallocate(msg%sparse_data)
        call gridcontrol_clear(msg%grid_control)
        call meshcontrol_clear(msg%mesh_control)
        call treecontrol_clear(msg%tree_control)
    end subroutine topology_clear


    logical pure function topology_is_empty(msg) result(empty)
        type(Topology), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%type /= 0) then
            empty = .false.
            return
        end if
        if (msg%ndim /= 0) then
            empty = .false.
            return
        end if
        if (msg%basis /= 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%filename) > 0) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%info) > 0) then
            empty = .false.
            return
        end if
        if (.not. elements_is_empty(msg%nodes)) then
            empty = .false.
            return
        end if
        if (.not. elements_is_empty(msg%edges)) then
            empty = .false.
            return
        end if
        if (.not. elements_is_empty(msg%faces)) then
            empty = .false.
            return
        end if
        if (.not. elements_is_empty(msg%cells)) then
            empty = .false.
            return
        end if
        if (.not. shape_is_empty(msg%implicit_shape)) then
            empty = .false.
            return
        end if
        if (.not. record64_is_empty(msg%data)) then
            empty = .false.
            return
        end if
        if (allocated(msg%sparse_data)) then
            empty = .false.
            return
        end if
        if (.not. gridcontrol_is_empty(msg%grid_control)) then
            empty = .false.
            return
        end if
        if (.not. meshcontrol_is_empty(msg%mesh_control)) then
            empty = .false.
            return
        end if
        if (.not. treecontrol_is_empty(msg%tree_control)) then
            empty = .false.
            return
        end if
    end function topology_is_empty


    subroutine topology_append(arr, elem)
        type(Topology), allocatable, intent(inout) :: arr(:)
        type(Topology), intent(in) :: elem
        type(Topology), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine topology_append


    subroutine topology_encode(msg, buf)
        type(Topology), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_sparse_data
        n_sparse_data = 0
        if (allocated(msg%sparse_data)) n_sparse_data = size(msg%sparse_data)
        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_u32_field(buf, 2, msg%type)
        call xc_put_u32_field(buf, 3, msg%ndim)
        call xc_put_u32_field(buf, 4, msg%basis)
        call xc_put_str_field(buf, 5, msg%filename)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 6, sb)
        end if
        call xc_put_str_field(buf, 7, msg%info)
        if (.not. elements_is_empty(msg%nodes)) then
            call xc_buf_reset(sb)
            call elements_encode(msg%nodes, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        if (.not. elements_is_empty(msg%edges)) then
            call xc_buf_reset(sb)
            call elements_encode(msg%edges, sb)
            call xc_put_msg_field(buf, 11, sb)
        end if
        if (.not. elements_is_empty(msg%faces)) then
            call xc_buf_reset(sb)
            call elements_encode(msg%faces, sb)
            call xc_put_msg_field(buf, 12, sb)
        end if
        if (.not. elements_is_empty(msg%cells)) then
            call xc_buf_reset(sb)
            call elements_encode(msg%cells, sb)
            call xc_put_msg_field(buf, 13, sb)
        end if
        if (.not. shape_is_empty(msg%implicit_shape)) then
            call xc_buf_reset(sb)
            call shape_encode(msg%implicit_shape, sb)
            call xc_put_msg_field(buf, 14, sb)
        end if
        if (.not. record64_is_empty(msg%data)) then
            call xc_buf_reset(sb)
            call record64_encode(msg%data, sb)
            call xc_put_msg_field(buf, 15, sb)
        end if
        if (allocated(msg%sparse_data)) then
            do i = 1, n_sparse_data
                call xc_buf_reset(sb)
                call sparsematrix_encode(msg%sparse_data(i), sb)
                call xc_put_msg_field(buf, 16, sb)
            end do
        end if
        if (.not. gridcontrol_is_empty(msg%grid_control)) then
            call xc_buf_reset(sb)
            call gridcontrol_encode(msg%grid_control, sb)
            call xc_put_msg_field(buf, 20, sb)
        end if
        if (.not. meshcontrol_is_empty(msg%mesh_control)) then
            call xc_buf_reset(sb)
            call meshcontrol_encode(msg%mesh_control, sb)
            call xc_put_msg_field(buf, 21, sb)
        end if
        if (.not. treecontrol_is_empty(msg%tree_control)) then
            call xc_buf_reset(sb)
            call treecontrol_encode(msg%tree_control, sb)
            call xc_put_msg_field(buf, 22, sb)
        end if
    end subroutine topology_encode


    subroutine topology_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Topology), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! name : string
                call xc_take_str(bytes, p, hi, wt, msg%name, ok2)
            case (2)  ! type : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%type, ok2)
            case (3)  ! ndim : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%ndim, ok2)
            case (4)  ! basis : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%basis, ok2)
            case (5)  ! filename : string
                call xc_take_str(bytes, p, hi, wt, msg%filename, ok2)
            case (6)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (7)  ! info : string
                call xc_take_str(bytes, p, hi, wt, msg%info, ok2)
            case (10)  ! nodes : Elements
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call elements_parse(bytes, tlo, thi, msg%nodes, ok2)
            case (11)  ! edges : Elements
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call elements_parse(bytes, tlo, thi, msg%edges, ok2)
            case (12)  ! faces : Elements
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call elements_parse(bytes, tlo, thi, msg%faces, ok2)
            case (13)  ! cells : Elements
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call elements_parse(bytes, tlo, thi, msg%cells, ok2)
            case (14)  ! implicit_shape : Shape
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call shape_parse(bytes, tlo, thi, msg%implicit_shape, ok2)
            case (15)  ! data : Record64
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call record64_parse(bytes, tlo, thi, msg%data, ok2)
            case (16)  ! sparse_data : repeated SparseMatrix
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(SparseMatrix) :: elem
                        logical :: oko
                        call sparsematrix_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call sparsematrix_append(msg%sparse_data, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (20)  ! grid_control : GridControl
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call gridcontrol_parse(bytes, tlo, thi, msg%grid_control, ok2)
            case (21)  ! mesh_control : MeshControl
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call meshcontrol_parse(bytes, tlo, thi, msg%mesh_control, ok2)
            case (22)  ! tree_control : TreeControl
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call treecontrol_parse(bytes, tlo, thi, msg%tree_control, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine topology_parse


    subroutine topology_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Topology), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call topology_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine topology_save

    subroutine topology_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Topology), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call topology_clear(msg)
        if (buf%n > 0) then
            call topology_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine topology_load

end module xc_spatial