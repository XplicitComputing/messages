!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: meta.proto                                    !
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--

module xc_meta
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_wire
    use xc_spatial
    use xc_vector
    implicit none
    private

    public :: GraphicsControl, Representation, Visual, Meta, SliceControl, CameraControl
    public :: graphicscontrol_clear, graphicscontrol_is_empty, graphicscontrol_append, &
    graphicscontrol_encode, graphicscontrol_parse, graphicscontrol_save, graphicscontrol_load, &
    representation_clear, representation_is_empty, representation_append, representation_encode, &
    representation_parse, representation_save, representation_load, visual_clear, &
    visual_is_empty, visual_append, visual_encode, visual_parse, visual_save, visual_load, &
    meta_clear, meta_is_empty, meta_append, meta_encode, meta_parse, meta_save, meta_load, &
    slicecontrol_clear, slicecontrol_is_empty, slicecontrol_append, slicecontrol_encode, &
    slicecontrol_parse, slicecontrol_save, slicecontrol_load, cameracontrol_clear, &
    cameracontrol_is_empty, cameracontrol_append, cameracontrol_encode, cameracontrol_parse, &
    cameracontrol_save, cameracontrol_load

! ------------------------------------------------------------------
!  message types (field layout mirrors the proto definition)
! ------------------------------------------------------------------
    type, public :: GraphicsControl
        integer(int32) :: mode = 0
        integer(int32) :: style = 0
        real(real32), allocatable :: color(:)
        real(real32) :: alpha = 0.0_real32
        real(real32) :: point_width = 0.0_real32
        real(real32) :: line_width = 0.0_real32
        logical :: visible = .false.
    end type GraphicsControl

    type, public :: Representation
        character(len=:), allocatable :: property_key
        integer(int32) :: color_map = 0
        integer(int32) :: component = 0
        logical :: auto_range = .false.
        logical :: use_default_key = .false.
        logical :: color_out_of_range = .false.
        logical :: use_magnitude = .false.
        real(real32) :: displacement_multiplier = 0.0_real32
        real(real32), allocatable :: range(:)
    end type Representation

    type, public :: Visual
        type(Zone) :: region  ! embedded Zone
        type(GraphicsControl) :: control  ! embedded GraphicsControl
        type(Representation) :: representation  ! embedded Representation
        integer(int32), allocatable :: points(:)
        integer(int32), allocatable :: lines(:)
        integer(int32), allocatable :: triangles(:)
        integer(int32), allocatable :: indices_per_element(:)
        integer(int32), allocatable :: elements_to_indices(:)
        integer(int32), allocatable :: indices_to_elements(:)
        type(Vector32), allocatable :: extras(:)  ! repeated Vector32
    end type Visual

    type, public :: Meta
        character(len=:), allocatable :: name
        integer(int64) :: uid = 0_int64
        character(len=:), allocatable :: directory
        character(len=:), allocatable :: symbol
        character(len=:), allocatable :: owner
        character(len=:), allocatable :: comments
        character(len=:), allocatable :: series
        character(len=:), allocatable :: sys_info
        character(len=:), allocatable :: geom_info
        integer(int64) :: parent = 0_int64
        integer(int64) :: created = 0_int64
        integer(int64) :: saved = 0_int64
        integer(int64) :: modified = 0_int64
        integer(int64) :: iteration = 0_int64
        integer(int64) :: save_interval = 0_int64
        logical :: enabled = .false.
        logical :: locked = .false.
        logical :: auto_save = .false.
        logical :: lightweight = .false.
        type(Revision) :: revision  ! embedded Revision
        type(Revision) :: version  ! embedded Revision
        type(Extrema) :: bounds  ! embedded Extrema
        character(len=:), allocatable :: url
        type(GraphicsControl) :: appearance  ! embedded GraphicsControl
        integer(int64), allocatable :: children(:)
        integer(int32), allocatable :: groups(:)
        integer(int32), allocatable :: loops(:)
        integer(int32), allocatable :: surfaces(:)
        integer(int32), allocatable :: volumes(:)
        real(real64), allocatable :: global_transform(:)
        real(real64), allocatable :: global_rate(:)
        real(real64), allocatable :: global_accel(:)
        type(xc_str), allocatable :: properties(:)
        type(Visual), allocatable :: media(:)  ! repeated Visual
        real(real32), allocatable :: symbol_transform(:)
        integer(int32) :: length_units = 0
        integer(int32) :: geometric_length_units = 0
    end type Meta

    type, public :: SliceControl
        character(len=:), allocatable :: name
        real(real64), allocatable :: center(:)
        real(real64), allocatable :: normal(:)
        logical :: intersect = .false.
        logical :: negative = .false.
        logical :: positive = .false.
    end type SliceControl

    type, public :: CameraControl
        real(real32), allocatable :: subject(:)
        real(real32), allocatable :: offset(:)
        real(real32), allocatable :: angle(:)
        real(real32) :: scene_time = 0.0_real32
        real(real32) :: magnification = 0.0_real32
        real(real32) :: time_constant = 0.0_real32
        real(real32) :: pan_sensitivity = 0.0_real32
        real(real32) :: rotation_sensitivity = 0.0_real32
        real(real32) :: zoom_sensitivity = 0.0_real32
        real(real32) :: znear = 0.0_real32
        real(real32) :: zfar = 0.0_real32
        real(real32) :: aov = 0.0_real32
        integer(int32), allocatable :: resolution(:)
        logical :: perspective = .false.
        logical :: smooth = .false.
        logical :: orbit = .false.
        logical :: follow = .false.
    end type CameraControl

    contains

! ------------------------------------------------------------------
!  accessors: clear / is_empty / append / encode / parse / save / load
! ------------------------------------------------------------------
! ---- GraphicsControl (field numbers per meta.proto) ----

    subroutine graphicscontrol_clear(msg)
        type(GraphicsControl), intent(inout) :: msg
        msg%mode = 0
        msg%style = 0
        if (allocated(msg%color)) deallocate(msg%color)
        msg%alpha = 0.0_real32
        msg%point_width = 0.0_real32
        msg%line_width = 0.0_real32
        msg%visible = .false.
    end subroutine graphicscontrol_clear


    logical pure function graphicscontrol_is_empty(msg) result(empty)
        type(GraphicsControl), intent(in) :: msg
        empty = .true.
        if (msg%mode /= 0) then
            empty = .false.
            return
        end if
        if (msg%style /= 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%color)) then
            if (size(msg%color) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%alpha /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%point_width /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%line_width /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%visible) then
            empty = .false.
            return
        end if
    end function graphicscontrol_is_empty


    subroutine graphicscontrol_append(arr, elem)
        type(GraphicsControl), allocatable, intent(inout) :: arr(:)
        type(GraphicsControl), intent(in) :: elem
        type(GraphicsControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine graphicscontrol_append


    subroutine graphicscontrol_encode(msg, buf)
        type(GraphicsControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_u32_field(buf, 1, msg%mode)
        call xc_put_u32_field(buf, 2, msg%style)
        if (allocated(msg%color)) call xc_put_packed_f32_field(buf, 4, msg%color)
        call xc_put_f32_field(buf, 5, msg%alpha)
        call xc_put_f32_field(buf, 6, msg%point_width)
        call xc_put_f32_field(buf, 7, msg%line_width)
        call xc_put_bool_field(buf, 10, msg%visible)
    end subroutine graphicscontrol_encode


    subroutine graphicscontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(GraphicsControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! mode : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%mode, ok2)
            case (2)  ! style : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%style, ok2)
            case (4)  ! color : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%color, ok2)
            case (5)  ! alpha : float
                call xc_take_f32(bytes, p, hi, wt, msg%alpha, ok2)
            case (6)  ! point_width : float
                call xc_take_f32(bytes, p, hi, wt, msg%point_width, ok2)
            case (7)  ! line_width : float
                call xc_take_f32(bytes, p, hi, wt, msg%line_width, ok2)
            case (10)  ! visible : bool
                call xc_take_bool(bytes, p, hi, wt, msg%visible, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine graphicscontrol_parse


    subroutine graphicscontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(GraphicsControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call graphicscontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine graphicscontrol_save

    subroutine graphicscontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(GraphicsControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call graphicscontrol_clear(msg)
        if (buf%n > 0) then
            call graphicscontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine graphicscontrol_load

! ---- Representation (field numbers per meta.proto) ----

    subroutine representation_clear(msg)
        type(Representation), intent(inout) :: msg
        if (allocated(msg%property_key)) deallocate(msg%property_key)
        msg%color_map = 0
        msg%component = 0
        msg%auto_range = .false.
        msg%use_default_key = .false.
        msg%color_out_of_range = .false.
        msg%use_magnitude = .false.
        msg%displacement_multiplier = 0.0_real32
        if (allocated(msg%range)) deallocate(msg%range)
    end subroutine representation_clear


    logical pure function representation_is_empty(msg) result(empty)
        type(Representation), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%property_key) > 0) then
            empty = .false.
            return
        end if
        if (msg%color_map /= 0) then
            empty = .false.
            return
        end if
        if (msg%component /= 0) then
            empty = .false.
            return
        end if
        if (msg%auto_range) then
            empty = .false.
            return
        end if
        if (msg%use_default_key) then
            empty = .false.
            return
        end if
        if (msg%color_out_of_range) then
            empty = .false.
            return
        end if
        if (msg%use_magnitude) then
            empty = .false.
            return
        end if
        if (msg%displacement_multiplier /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (allocated(msg%range)) then
            if (size(msg%range) > 0) then
                empty = .false.
                return
            end if
        end if
    end function representation_is_empty


    subroutine representation_append(arr, elem)
        type(Representation), allocatable, intent(inout) :: arr(:)
        type(Representation), intent(in) :: elem
        type(Representation), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine representation_append


    subroutine representation_encode(msg, buf)
        type(Representation), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_str_field(buf, 1, msg%property_key)
        call xc_put_u32_field(buf, 2, msg%color_map)
        call xc_put_u32_field(buf, 3, msg%component)
        call xc_put_bool_field(buf, 4, msg%auto_range)
        call xc_put_bool_field(buf, 5, msg%use_default_key)
        call xc_put_bool_field(buf, 6, msg%color_out_of_range)
        call xc_put_bool_field(buf, 7, msg%use_magnitude)
        call xc_put_f32_field(buf, 9, msg%displacement_multiplier)
        if (allocated(msg%range)) call xc_put_packed_f32_field(buf, 10, msg%range)
    end subroutine representation_encode


    subroutine representation_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Representation), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! property_key : string
                call xc_take_str(bytes, p, hi, wt, msg%property_key, ok2)
            case (2)  ! color_map : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%color_map, ok2)
            case (3)  ! component : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%component, ok2)
            case (4)  ! auto_range : bool
                call xc_take_bool(bytes, p, hi, wt, msg%auto_range, ok2)
            case (5)  ! use_default_key : bool
                call xc_take_bool(bytes, p, hi, wt, msg%use_default_key, ok2)
            case (6)  ! color_out_of_range : bool
                call xc_take_bool(bytes, p, hi, wt, msg%color_out_of_range, ok2)
            case (7)  ! use_magnitude : bool
                call xc_take_bool(bytes, p, hi, wt, msg%use_magnitude, ok2)
            case (9)  ! displacement_multiplier : float
                call xc_take_f32(bytes, p, hi, wt, msg%displacement_multiplier, ok2)
            case (10)  ! range : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%range, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine representation_parse


    subroutine representation_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Representation), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call representation_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine representation_save

    subroutine representation_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Representation), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call representation_clear(msg)
        if (buf%n > 0) then
            call representation_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine representation_load

! ---- Visual (field numbers per meta.proto) ----

    subroutine visual_clear(msg)
        type(Visual), intent(inout) :: msg
        call zone_clear(msg%region)
        call graphicscontrol_clear(msg%control)
        call representation_clear(msg%representation)
        if (allocated(msg%points)) deallocate(msg%points)
        if (allocated(msg%lines)) deallocate(msg%lines)
        if (allocated(msg%triangles)) deallocate(msg%triangles)
        if (allocated(msg%indices_per_element)) deallocate(msg%indices_per_element)
        if (allocated(msg%elements_to_indices)) deallocate(msg%elements_to_indices)
        if (allocated(msg%indices_to_elements)) deallocate(msg%indices_to_elements)
        if (allocated(msg%extras)) deallocate(msg%extras)
    end subroutine visual_clear


    logical pure function visual_is_empty(msg) result(empty)
        type(Visual), intent(in) :: msg
        empty = .true.
        if (.not. zone_is_empty(msg%region)) then
            empty = .false.
            return
        end if
        if (.not. graphicscontrol_is_empty(msg%control)) then
            empty = .false.
            return
        end if
        if (.not. representation_is_empty(msg%representation)) then
            empty = .false.
            return
        end if
        if (allocated(msg%points)) then
            if (size(msg%points) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%lines)) then
            if (size(msg%lines) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%triangles)) then
            if (size(msg%triangles) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%indices_per_element)) then
            if (size(msg%indices_per_element) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%elements_to_indices)) then
            if (size(msg%elements_to_indices) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%indices_to_elements)) then
            if (size(msg%indices_to_elements) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%extras)) then
            empty = .false.
            return
        end if
    end function visual_is_empty


    subroutine visual_append(arr, elem)
        type(Visual), allocatable, intent(inout) :: arr(:)
        type(Visual), intent(in) :: elem
        type(Visual), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine visual_append


    subroutine visual_encode(msg, buf)
        type(Visual), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_extras
        n_extras = 0
        if (allocated(msg%extras)) n_extras = size(msg%extras)
        if (.not. zone_is_empty(msg%region)) then
            call xc_buf_reset(sb)
            call zone_encode(msg%region, sb)
            call xc_put_msg_field(buf, 1, sb)
        end if
        if (.not. graphicscontrol_is_empty(msg%control)) then
            call xc_buf_reset(sb)
            call graphicscontrol_encode(msg%control, sb)
            call xc_put_msg_field(buf, 2, sb)
        end if
        if (.not. representation_is_empty(msg%representation)) then
            call xc_buf_reset(sb)
            call representation_encode(msg%representation, sb)
            call xc_put_msg_field(buf, 3, sb)
        end if
        if (allocated(msg%points)) call xc_put_packed_u32_field(buf, 5, msg%points)
        if (allocated(msg%lines)) call xc_put_packed_u32_field(buf, 6, msg%lines)
        if (allocated(msg%triangles)) call xc_put_packed_u32_field(buf, 7, msg%triangles)
        if (allocated(msg%indices_per_element)) call xc_put_packed_u32_field(buf, 8, msg%indices_per_element)
        if (allocated(msg%elements_to_indices)) call xc_put_packed_u32_field(buf, 9, msg%elements_to_indices)
        if (allocated(msg%indices_to_elements)) call xc_put_packed_u32_field(buf, 10, msg%indices_to_elements)
        if (allocated(msg%extras)) then
            do i = 1, n_extras
                call xc_buf_reset(sb)
                call vector32_encode(msg%extras(i), sb)
                call xc_put_msg_field(buf, 15, sb)
            end do
        end if
    end subroutine visual_encode


    subroutine visual_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Visual), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! region : Zone
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call zone_parse(bytes, tlo, thi, msg%region, ok2)
            case (2)  ! control : GraphicsControl
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call graphicscontrol_parse(bytes, tlo, thi, msg%control, ok2)
            case (3)  ! representation : Representation
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call representation_parse(bytes, tlo, thi, msg%representation, ok2)
            case (5)  ! points : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%points, ok2)
            case (6)  ! lines : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%lines, ok2)
            case (7)  ! triangles : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%triangles, ok2)
            case (8)  ! indices_per_element : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%indices_per_element, ok2)
            case (9)  ! elements_to_indices : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%elements_to_indices, ok2)
            case (10)  ! indices_to_elements : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%indices_to_elements, ok2)
            case (15)  ! extras : repeated Vector32
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Vector32) :: elem
                        logical :: oko
                        call vector32_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call vector32_append(msg%extras, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine visual_parse


    subroutine visual_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Visual), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call visual_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine visual_save

    subroutine visual_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Visual), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call visual_clear(msg)
        if (buf%n > 0) then
            call visual_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine visual_load

! ---- Meta (field numbers per meta.proto) ----

    subroutine meta_clear(msg)
        type(Meta), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%uid = 0_int64
        if (allocated(msg%directory)) deallocate(msg%directory)
        if (allocated(msg%symbol)) deallocate(msg%symbol)
        if (allocated(msg%owner)) deallocate(msg%owner)
        if (allocated(msg%comments)) deallocate(msg%comments)
        if (allocated(msg%series)) deallocate(msg%series)
        if (allocated(msg%sys_info)) deallocate(msg%sys_info)
        if (allocated(msg%geom_info)) deallocate(msg%geom_info)
        msg%parent = 0_int64
        msg%created = 0_int64
        msg%saved = 0_int64
        msg%modified = 0_int64
        msg%iteration = 0_int64
        msg%save_interval = 0_int64
        msg%enabled = .false.
        msg%locked = .false.
        msg%auto_save = .false.
        msg%lightweight = .false.
        call revision_clear(msg%revision)
        call revision_clear(msg%version)
        call extrema_clear(msg%bounds)
        if (allocated(msg%url)) deallocate(msg%url)
        call graphicscontrol_clear(msg%appearance)
        if (allocated(msg%children)) deallocate(msg%children)
        if (allocated(msg%groups)) deallocate(msg%groups)
        if (allocated(msg%loops)) deallocate(msg%loops)
        if (allocated(msg%surfaces)) deallocate(msg%surfaces)
        if (allocated(msg%volumes)) deallocate(msg%volumes)
        if (allocated(msg%global_transform)) deallocate(msg%global_transform)
        if (allocated(msg%global_rate)) deallocate(msg%global_rate)
        if (allocated(msg%global_accel)) deallocate(msg%global_accel)
        if (allocated(msg%properties)) deallocate(msg%properties)
        if (allocated(msg%media)) deallocate(msg%media)
        if (allocated(msg%symbol_transform)) deallocate(msg%symbol_transform)
        msg%length_units = 0
        msg%geometric_length_units = 0
    end subroutine meta_clear


    logical pure function meta_is_empty(msg) result(empty)
        type(Meta), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%uid /= 0_int64) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%directory) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%symbol) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%owner) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%comments) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%series) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%sys_info) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%geom_info) > 0) then
            empty = .false.
            return
        end if
        if (msg%parent /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%created /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%saved /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%modified /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%iteration /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%save_interval /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%enabled) then
            empty = .false.
            return
        end if
        if (msg%locked) then
            empty = .false.
            return
        end if
        if (msg%auto_save) then
            empty = .false.
            return
        end if
        if (msg%lightweight) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%version)) then
            empty = .false.
            return
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%url) > 0) then
            empty = .false.
            return
        end if
        if (.not. graphicscontrol_is_empty(msg%appearance)) then
            empty = .false.
            return
        end if
        if (allocated(msg%children)) then
            if (size(msg%children) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%groups)) then
            if (size(msg%groups) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%loops)) then
            if (size(msg%loops) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%surfaces)) then
            if (size(msg%surfaces) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%volumes)) then
            if (size(msg%volumes) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%global_transform)) then
            if (size(msg%global_transform) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%global_rate)) then
            if (size(msg%global_rate) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%global_accel)) then
            if (size(msg%global_accel) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%properties)) then
            if (size(msg%properties) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%media)) then
            empty = .false.
            return
        end if
        if (allocated(msg%symbol_transform)) then
            if (size(msg%symbol_transform) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%length_units /= 0) then
            empty = .false.
            return
        end if
        if (msg%geometric_length_units /= 0) then
            empty = .false.
            return
        end if
    end function meta_is_empty


    subroutine meta_append(arr, elem)
        type(Meta), allocatable, intent(inout) :: arr(:)
        type(Meta), intent(in) :: elem
        type(Meta), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine meta_append


    subroutine meta_encode(msg, buf)
        type(Meta), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_properties
        integer :: n_media
        n_properties = 0
        if (allocated(msg%properties)) n_properties = size(msg%properties)
        n_media = 0
        if (allocated(msg%media)) n_media = size(msg%media)
        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_i64_field(buf, 2, msg%uid)
        call xc_put_str_field(buf, 3, msg%directory)
        call xc_put_str_field(buf, 4, msg%symbol)
        call xc_put_str_field(buf, 5, msg%owner)
        call xc_put_str_field(buf, 6, msg%comments)
        call xc_put_str_field(buf, 7, msg%series)
        call xc_put_str_field(buf, 8, msg%sys_info)
        call xc_put_str_field(buf, 9, msg%geom_info)
        call xc_put_i64_field(buf, 10, msg%parent)
        call xc_put_i64_field(buf, 11, msg%created)
        call xc_put_i64_field(buf, 12, msg%saved)
        call xc_put_i64_field(buf, 13, msg%modified)
        call xc_put_u64_field(buf, 14, msg%iteration)
        call xc_put_u64_field(buf, 15, msg%save_interval)
        call xc_put_bool_field(buf, 16, msg%enabled)
        call xc_put_bool_field(buf, 17, msg%locked)
        call xc_put_bool_field(buf, 18, msg%auto_save)
        call xc_put_bool_field(buf, 19, msg%lightweight)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 20, sb)
        end if
        if (.not. revision_is_empty(msg%version)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%version, sb)
            call xc_put_msg_field(buf, 21, sb)
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 22, sb)
        end if
        call xc_put_str_field(buf, 23, msg%url)
        if (.not. graphicscontrol_is_empty(msg%appearance)) then
            call xc_buf_reset(sb)
            call graphicscontrol_encode(msg%appearance, sb)
            call xc_put_msg_field(buf, 24, sb)
        end if
        if (allocated(msg%children)) call xc_put_packed_i64_field(buf, 25, msg%children)
        if (allocated(msg%groups)) call xc_put_packed_i32_field(buf, 26, msg%groups)
        if (allocated(msg%loops)) call xc_put_packed_i32_field(buf, 27, msg%loops)
        if (allocated(msg%surfaces)) call xc_put_packed_i32_field(buf, 28, msg%surfaces)
        if (allocated(msg%volumes)) call xc_put_packed_i32_field(buf, 29, msg%volumes)
        if (allocated(msg%global_transform)) call xc_put_packed_f64_field(buf, 30, msg%global_transform)
        if (allocated(msg%global_rate)) call xc_put_packed_f64_field(buf, 31, msg%global_rate)
        if (allocated(msg%global_accel)) call xc_put_packed_f64_field(buf, 32, msg%global_accel)
        do i = 1, n_properties
            call xc_put_str_elem(buf, 33, msg%properties(i))
        end do
        if (allocated(msg%media)) then
            do i = 1, n_media
                call xc_buf_reset(sb)
                call visual_encode(msg%media(i), sb)
                call xc_put_msg_field(buf, 34, sb)
            end do
        end if
        if (allocated(msg%symbol_transform)) call xc_put_packed_f32_field(buf, 35, msg%symbol_transform)
        call xc_put_u32_field(buf, 40, msg%length_units)
        call xc_put_u32_field(buf, 41, msg%geometric_length_units)
    end subroutine meta_encode


    subroutine meta_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Meta), intent(inout) :: msg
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
            case (2)  ! uid : int64
                call xc_take_i64(bytes, p, hi, wt, msg%uid, ok2)
            case (3)  ! directory : string
                call xc_take_str(bytes, p, hi, wt, msg%directory, ok2)
            case (4)  ! symbol : string
                call xc_take_str(bytes, p, hi, wt, msg%symbol, ok2)
            case (5)  ! owner : string
                call xc_take_str(bytes, p, hi, wt, msg%owner, ok2)
            case (6)  ! comments : string
                call xc_take_str(bytes, p, hi, wt, msg%comments, ok2)
            case (7)  ! series : string
                call xc_take_str(bytes, p, hi, wt, msg%series, ok2)
            case (8)  ! sys_info : string
                call xc_take_str(bytes, p, hi, wt, msg%sys_info, ok2)
            case (9)  ! geom_info : string
                call xc_take_str(bytes, p, hi, wt, msg%geom_info, ok2)
            case (10)  ! parent : int64
                call xc_take_i64(bytes, p, hi, wt, msg%parent, ok2)
            case (11)  ! created : int64
                call xc_take_i64(bytes, p, hi, wt, msg%created, ok2)
            case (12)  ! saved : int64
                call xc_take_i64(bytes, p, hi, wt, msg%saved, ok2)
            case (13)  ! modified : int64
                call xc_take_i64(bytes, p, hi, wt, msg%modified, ok2)
            case (14)  ! iteration : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%iteration, ok2)
            case (15)  ! save_interval : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%save_interval, ok2)
            case (16)  ! enabled : bool
                call xc_take_bool(bytes, p, hi, wt, msg%enabled, ok2)
            case (17)  ! locked : bool
                call xc_take_bool(bytes, p, hi, wt, msg%locked, ok2)
            case (18)  ! auto_save : bool
                call xc_take_bool(bytes, p, hi, wt, msg%auto_save, ok2)
            case (19)  ! lightweight : bool
                call xc_take_bool(bytes, p, hi, wt, msg%lightweight, ok2)
            case (20)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (21)  ! version : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%version, ok2)
            case (22)  ! bounds : Extrema
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call extrema_parse(bytes, tlo, thi, msg%bounds, ok2)
            case (23)  ! url : string
                call xc_take_str(bytes, p, hi, wt, msg%url, ok2)
            case (24)  ! appearance : GraphicsControl
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call graphicscontrol_parse(bytes, tlo, thi, msg%appearance, ok2)
            case (25)  ! children : int64
                call xc_take_packed_i64(bytes, p, hi, wt, msg%children, ok2)
            case (26)  ! groups : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%groups, ok2)
            case (27)  ! loops : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%loops, ok2)
            case (28)  ! surfaces : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%surfaces, ok2)
            case (29)  ! volumes : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%volumes, ok2)
            case (30)  ! global_transform : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%global_transform, ok2)
            case (31)  ! global_rate : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%global_rate, ok2)
            case (32)  ! global_accel : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%global_accel, ok2)
            case (33)  ! properties : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%properties, tmp)
                end block
            case (34)  ! media : repeated Visual
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Visual) :: elem
                        logical :: oko
                        call visual_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call visual_append(msg%media, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (35)  ! symbol_transform : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%symbol_transform, ok2)
            case (40)  ! length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%length_units, ok2)
            case (41)  ! geometric_length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%geometric_length_units, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine meta_parse


    subroutine meta_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Meta), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call meta_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine meta_save

    subroutine meta_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Meta), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call meta_clear(msg)
        if (buf%n > 0) then
            call meta_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine meta_load

! ---- SliceControl (field numbers per meta.proto) ----

    subroutine slicecontrol_clear(msg)
        type(SliceControl), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%center)) deallocate(msg%center)
        if (allocated(msg%normal)) deallocate(msg%normal)
        msg%intersect = .false.
        msg%negative = .false.
        msg%positive = .false.
    end subroutine slicecontrol_clear


    logical pure function slicecontrol_is_empty(msg) result(empty)
        type(SliceControl), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%center)) then
            if (size(msg%center) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%normal)) then
            if (size(msg%normal) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%intersect) then
            empty = .false.
            return
        end if
        if (msg%negative) then
            empty = .false.
            return
        end if
        if (msg%positive) then
            empty = .false.
            return
        end if
    end function slicecontrol_is_empty


    subroutine slicecontrol_append(arr, elem)
        type(SliceControl), allocatable, intent(inout) :: arr(:)
        type(SliceControl), intent(in) :: elem
        type(SliceControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine slicecontrol_append


    subroutine slicecontrol_encode(msg, buf)
        type(SliceControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_str_field(buf, 1, msg%name)
        if (allocated(msg%center)) call xc_put_packed_f64_field(buf, 2, msg%center)
        if (allocated(msg%normal)) call xc_put_packed_f64_field(buf, 3, msg%normal)
        call xc_put_bool_field(buf, 4, msg%intersect)
        call xc_put_bool_field(buf, 5, msg%negative)
        call xc_put_bool_field(buf, 6, msg%positive)
    end subroutine slicecontrol_encode


    subroutine slicecontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(SliceControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! name : string
                call xc_take_str(bytes, p, hi, wt, msg%name, ok2)
            case (2)  ! center : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%center, ok2)
            case (3)  ! normal : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%normal, ok2)
            case (4)  ! intersect : bool
                call xc_take_bool(bytes, p, hi, wt, msg%intersect, ok2)
            case (5)  ! negative : bool
                call xc_take_bool(bytes, p, hi, wt, msg%negative, ok2)
            case (6)  ! positive : bool
                call xc_take_bool(bytes, p, hi, wt, msg%positive, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine slicecontrol_parse


    subroutine slicecontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(SliceControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call slicecontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine slicecontrol_save

    subroutine slicecontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(SliceControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call slicecontrol_clear(msg)
        if (buf%n > 0) then
            call slicecontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine slicecontrol_load

! ---- CameraControl (field numbers per meta.proto) ----

    subroutine cameracontrol_clear(msg)
        type(CameraControl), intent(inout) :: msg
        if (allocated(msg%subject)) deallocate(msg%subject)
        if (allocated(msg%offset)) deallocate(msg%offset)
        if (allocated(msg%angle)) deallocate(msg%angle)
        msg%scene_time = 0.0_real32
        msg%magnification = 0.0_real32
        msg%time_constant = 0.0_real32
        msg%pan_sensitivity = 0.0_real32
        msg%rotation_sensitivity = 0.0_real32
        msg%zoom_sensitivity = 0.0_real32
        msg%znear = 0.0_real32
        msg%zfar = 0.0_real32
        msg%aov = 0.0_real32
        if (allocated(msg%resolution)) deallocate(msg%resolution)
        msg%perspective = .false.
        msg%smooth = .false.
        msg%orbit = .false.
        msg%follow = .false.
    end subroutine cameracontrol_clear


    logical pure function cameracontrol_is_empty(msg) result(empty)
        type(CameraControl), intent(in) :: msg
        empty = .true.
        if (allocated(msg%subject)) then
            if (size(msg%subject) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%offset)) then
            if (size(msg%offset) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%angle)) then
            if (size(msg%angle) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%scene_time /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%magnification /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%time_constant /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%pan_sensitivity /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%rotation_sensitivity /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%zoom_sensitivity /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%znear /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%zfar /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (msg%aov /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (allocated(msg%resolution)) then
            if (size(msg%resolution) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%perspective) then
            empty = .false.
            return
        end if
        if (msg%smooth) then
            empty = .false.
            return
        end if
        if (msg%orbit) then
            empty = .false.
            return
        end if
        if (msg%follow) then
            empty = .false.
            return
        end if
    end function cameracontrol_is_empty


    subroutine cameracontrol_append(arr, elem)
        type(CameraControl), allocatable, intent(inout) :: arr(:)
        type(CameraControl), intent(in) :: elem
        type(CameraControl), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine cameracontrol_append


    subroutine cameracontrol_encode(msg, buf)
        type(CameraControl), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        if (allocated(msg%subject)) call xc_put_packed_f32_field(buf, 1, msg%subject)
        if (allocated(msg%offset)) call xc_put_packed_f32_field(buf, 2, msg%offset)
        if (allocated(msg%angle)) call xc_put_packed_f32_field(buf, 3, msg%angle)
        call xc_put_f32_field(buf, 4, msg%scene_time)
        call xc_put_f32_field(buf, 5, msg%magnification)
        call xc_put_f32_field(buf, 6, msg%time_constant)
        call xc_put_f32_field(buf, 7, msg%pan_sensitivity)
        call xc_put_f32_field(buf, 8, msg%rotation_sensitivity)
        call xc_put_f32_field(buf, 9, msg%zoom_sensitivity)
        call xc_put_f32_field(buf, 10, msg%znear)
        call xc_put_f32_field(buf, 11, msg%zfar)
        call xc_put_f32_field(buf, 12, msg%aov)
        if (allocated(msg%resolution)) call xc_put_packed_u32_field(buf, 13, msg%resolution)
        call xc_put_bool_field(buf, 15, msg%perspective)
        call xc_put_bool_field(buf, 16, msg%smooth)
        call xc_put_bool_field(buf, 17, msg%orbit)
        call xc_put_bool_field(buf, 18, msg%follow)
    end subroutine cameracontrol_encode


    subroutine cameracontrol_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(CameraControl), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! subject : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%subject, ok2)
            case (2)  ! offset : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%offset, ok2)
            case (3)  ! angle : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%angle, ok2)
            case (4)  ! scene_time : float
                call xc_take_f32(bytes, p, hi, wt, msg%scene_time, ok2)
            case (5)  ! magnification : float
                call xc_take_f32(bytes, p, hi, wt, msg%magnification, ok2)
            case (6)  ! time_constant : float
                call xc_take_f32(bytes, p, hi, wt, msg%time_constant, ok2)
            case (7)  ! pan_sensitivity : float
                call xc_take_f32(bytes, p, hi, wt, msg%pan_sensitivity, ok2)
            case (8)  ! rotation_sensitivity : float
                call xc_take_f32(bytes, p, hi, wt, msg%rotation_sensitivity, ok2)
            case (9)  ! zoom_sensitivity : float
                call xc_take_f32(bytes, p, hi, wt, msg%zoom_sensitivity, ok2)
            case (10)  ! znear : float
                call xc_take_f32(bytes, p, hi, wt, msg%znear, ok2)
            case (11)  ! zfar : float
                call xc_take_f32(bytes, p, hi, wt, msg%zfar, ok2)
            case (12)  ! aov : float
                call xc_take_f32(bytes, p, hi, wt, msg%aov, ok2)
            case (13)  ! resolution : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%resolution, ok2)
            case (15)  ! perspective : bool
                call xc_take_bool(bytes, p, hi, wt, msg%perspective, ok2)
            case (16)  ! smooth : bool
                call xc_take_bool(bytes, p, hi, wt, msg%smooth, ok2)
            case (17)  ! orbit : bool
                call xc_take_bool(bytes, p, hi, wt, msg%orbit, ok2)
            case (18)  ! follow : bool
                call xc_take_bool(bytes, p, hi, wt, msg%follow, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine cameracontrol_parse


    subroutine cameracontrol_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(CameraControl), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call cameracontrol_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine cameracontrol_save

    subroutine cameracontrol_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(CameraControl), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call cameracontrol_clear(msg)
        if (buf%n > 0) then
            call cameracontrol_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine cameracontrol_load

end module xc_meta