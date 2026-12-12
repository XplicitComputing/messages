!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: concept.proto                                 !
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--

module xc_concept
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_wire
    use xc_meta
    use xc_spatial
    use xc_vector
    implicit none
    private

    public :: Variables, Function, Command, Script, Model, Coupling, System
    public :: variables_clear, variables_is_empty, variables_append, variables_encode, &
    variables_parse, variables_save, variables_load, function_clear, function_is_empty, &
    function_append, function_encode, function_parse, function_save, function_load, &
    command_clear, command_is_empty, command_append, command_encode, command_parse, command_save, &
    command_load, command_append_ptr, script_clear, script_is_empty, script_append, &
    script_encode, script_parse, script_save, script_load, script_append_ptr, model_clear, &
    model_is_empty, model_append, model_encode, model_parse, model_save, model_load, &
    model_append_ptr, coupling_clear, coupling_is_empty, coupling_append, coupling_encode, &
    coupling_parse, coupling_save, coupling_load, system_clear, system_is_empty, system_append, &
    system_encode, system_parse, system_save, system_load

! ------------------------------------------------------------------
!  message types (field layout mirrors the proto definition)
! ------------------------------------------------------------------
    type, public :: Variables
        type(xc_str), allocatable :: int_names(:)
        integer(int32), allocatable :: int_values(:)
        type(xc_str), allocatable :: int_descriptions(:)
        type(xc_str), allocatable :: bool_names(:)
        logical, allocatable :: bool_values(:)
        type(xc_str), allocatable :: bool_descriptions(:)
        type(xc_str), allocatable :: double_names(:)
        real(real64), allocatable :: double_values(:)
        type(xc_str), allocatable :: double_descriptions(:)
        type(xc_str), allocatable :: string_names(:)
        type(xc_str), allocatable :: string_values(:)
        type(xc_str), allocatable :: string_descriptions(:)
    end type Variables

    type, public :: Function
        character(len=:), allocatable :: name
        type(xc_str), allocatable :: argument_types(:)
        type(xc_str), allocatable :: argument_descriptions(:)
        type(xc_str), allocatable :: inputs(:)
        type(xc_str), allocatable :: outputs(:)
        type(xc_str), allocatable :: constants(:)
        type(xc_str), allocatable :: to_be_defined(:)
        type(Vector64), allocatable :: data(:)  ! repeated Vector64
        logical :: cpu_capable = .false.
        logical :: gpu_capable = .false.
        logical :: include_as_preprocessor = .false.
        logical :: omit_from_main_loop = .false.
        logical :: include_as_postprocessor = .false.
        logical :: mutually_exclusive = .false.
        logical :: only_once = .false.
        logical :: push_front = .false.
        logical :: dont_flatten = .false.
        type(xc_str), allocatable :: optional_types(:)
        type(xc_str), allocatable :: optional_descriptions(:)
    end type Function

    type, public :: Command
        type(Function) :: function  ! embedded Function
        logical :: args_are_set = .false.
        logical :: is_ready = .false.
        integer(int64) :: exec_count = 0_int64
        integer(int64) :: simd_size = 0_int64
        integer(int64) :: version = 0_int64
        integer(int64) :: id = 0_int64
        integer(int64) :: n_kernel = 0_int64
        real(real32) :: progress = 0.0_real32
        character(len=:), allocatable :: msg
        type(Record64) :: data  ! embedded Record64
        type(Command), pointer :: before(:) => null()  ! repeated Command
        type(Command), pointer :: after(:) => null()  ! repeated Command
        integer(int32) :: region_type = 0
        integer(int32) :: region_id = 0
    end type Command

    type, public :: Script
        character(len=:), allocatable :: name
        character(len=:), allocatable :: msg
        character(len=:), allocatable :: source_code
        integer(int64) :: uid = 0_int64
        integer(int32) :: device = 0
        integer(int32) :: status = 0
        integer(int32) :: order = 0
        real(real32) :: progress = 0.0_real32
        type(Variables) :: variables  ! embedded Variables
        type(Command), allocatable :: sequence(:)  ! repeated Command
        type(Script), pointer :: before => null()  ! embedded Script
        type(Script), pointer :: after => null()  ! embedded Script
    end type Script

    type, public :: Model
        character(len=:), allocatable :: name
        type(xc_str), allocatable :: dofs(:)
        type(xc_str), allocatable :: algorithms(:)
        type(xc_str), allocatable :: available_outputs(:)
        type(xc_str), allocatable :: extra_properties(:)
        type(xc_str), allocatable :: compatible_conditions(:)
        type(Model), pointer :: sub_models(:) => null()  ! repeated Model
        type(Record64) :: default_data  ! embedded Record64
        type(Rule), allocatable :: rules(:)  ! repeated Rule
        type(Rule), allocatable :: mutex_stack(:)  ! repeated Rule
        type(SparseMatrix) :: markov_matrix  ! embedded SparseMatrix
    end type Model

    type, public :: Coupling
        character(len=:), allocatable :: source_system
        character(len=:), allocatable :: target_system
        integer(int64) :: source_uid = 0_int64
        integer(int64) :: target_uid = 0_int64
        type(Zone) :: source_region  ! embedded Zone
        type(Zone) :: target_region  ! embedded Zone
        integer(int32) :: sampling_mode = 0
        character(len=:), allocatable :: name
        type(xc_str), allocatable :: dofs(:)
        type(Representation) :: representation  ! embedded Representation
        logical :: enabled = .false.
        logical :: forward = .false.
        logical :: reverse = .false.
    end type Coupling

    type, public :: System
        type(Meta) :: meta  ! embedded Meta
        type(Script), allocatable :: script(:)  ! repeated Script
        real(real64), allocatable :: local_transform(:)
        real(real64), allocatable :: local_rate(:)
        real(real64), allocatable :: local_accel(:)
        type(xc_str), allocatable :: children(:)
        type(xc_str), allocatable :: referenced_files(:)
        type(File), allocatable :: embedded_files(:)  ! repeated File
        type(xc_str), allocatable :: notes(:)
        type(Coupling), allocatable :: couplings(:)  ! repeated Coupling
        type(Model), allocatable :: models(:)  ! repeated Model
        type(Record64) :: physical_constants  ! embedded Record64
        type(Command), allocatable :: conditions(:)  ! repeated Command
    end type System

    contains

! ------------------------------------------------------------------
!  accessors: clear / is_empty / append / encode / parse / save / load
! ------------------------------------------------------------------
! ---- Variables (field numbers per concept.proto) ----

    subroutine variables_clear(msg)
        type(Variables), intent(inout) :: msg
        if (allocated(msg%int_names)) deallocate(msg%int_names)
        if (allocated(msg%int_values)) deallocate(msg%int_values)
        if (allocated(msg%int_descriptions)) deallocate(msg%int_descriptions)
        if (allocated(msg%bool_names)) deallocate(msg%bool_names)
        if (allocated(msg%bool_values)) deallocate(msg%bool_values)
        if (allocated(msg%bool_descriptions)) deallocate(msg%bool_descriptions)
        if (allocated(msg%double_names)) deallocate(msg%double_names)
        if (allocated(msg%double_values)) deallocate(msg%double_values)
        if (allocated(msg%double_descriptions)) deallocate(msg%double_descriptions)
        if (allocated(msg%string_names)) deallocate(msg%string_names)
        if (allocated(msg%string_values)) deallocate(msg%string_values)
        if (allocated(msg%string_descriptions)) deallocate(msg%string_descriptions)
    end subroutine variables_clear


    logical pure function variables_is_empty(msg) result(empty)
        type(Variables), intent(in) :: msg
        empty = .true.
        if (allocated(msg%int_names)) then
            if (size(msg%int_names) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%int_values)) then
            if (size(msg%int_values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%int_descriptions)) then
            if (size(msg%int_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%bool_names)) then
            if (size(msg%bool_names) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%bool_values)) then
            if (size(msg%bool_values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%bool_descriptions)) then
            if (size(msg%bool_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%double_names)) then
            if (size(msg%double_names) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%double_values)) then
            if (size(msg%double_values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%double_descriptions)) then
            if (size(msg%double_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%string_names)) then
            if (size(msg%string_names) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%string_values)) then
            if (size(msg%string_values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%string_descriptions)) then
            if (size(msg%string_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
    end function variables_is_empty


    subroutine variables_append(arr, elem)
        type(Variables), allocatable, intent(inout) :: arr(:)
        type(Variables), intent(in) :: elem
        type(Variables), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine variables_append


    subroutine variables_encode(msg, buf)
        type(Variables), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        integer :: i
        integer :: n_int_names
        integer :: n_int_descriptions
        integer :: n_bool_names
        integer :: n_bool_descriptions
        integer :: n_double_names
        integer :: n_double_descriptions
        integer :: n_string_names
        integer :: n_string_values
        integer :: n_string_descriptions
        n_int_names = 0
        if (allocated(msg%int_names)) n_int_names = size(msg%int_names)
        n_int_descriptions = 0
        if (allocated(msg%int_descriptions)) n_int_descriptions = size(msg%int_descriptions)
        n_bool_names = 0
        if (allocated(msg%bool_names)) n_bool_names = size(msg%bool_names)
        n_bool_descriptions = 0
        if (allocated(msg%bool_descriptions)) n_bool_descriptions = size(msg%bool_descriptions)
        n_double_names = 0
        if (allocated(msg%double_names)) n_double_names = size(msg%double_names)
        n_double_descriptions = 0
        if (allocated(msg%double_descriptions)) n_double_descriptions = size(msg%double_descriptions)
        n_string_names = 0
        if (allocated(msg%string_names)) n_string_names = size(msg%string_names)
        n_string_values = 0
        if (allocated(msg%string_values)) n_string_values = size(msg%string_values)
        n_string_descriptions = 0
        if (allocated(msg%string_descriptions)) n_string_descriptions = size(msg%string_descriptions)
        do i = 1, n_int_names
            call xc_put_str_elem(buf, 2, msg%int_names(i))
        end do
        if (allocated(msg%int_values)) call xc_put_packed_i32_field(buf, 3, msg%int_values)
        do i = 1, n_int_descriptions
            call xc_put_str_elem(buf, 4, msg%int_descriptions(i))
        end do
        do i = 1, n_bool_names
            call xc_put_str_elem(buf, 6, msg%bool_names(i))
        end do
        if (allocated(msg%bool_values)) call xc_put_packed_bool_field(buf, 7, msg%bool_values)
        do i = 1, n_bool_descriptions
            call xc_put_str_elem(buf, 8, msg%bool_descriptions(i))
        end do
        do i = 1, n_double_names
            call xc_put_str_elem(buf, 10, msg%double_names(i))
        end do
        if (allocated(msg%double_values)) call xc_put_packed_f64_field(buf, 11, msg%double_values)
        do i = 1, n_double_descriptions
            call xc_put_str_elem(buf, 12, msg%double_descriptions(i))
        end do
        do i = 1, n_string_names
            call xc_put_str_elem(buf, 14, msg%string_names(i))
        end do
        do i = 1, n_string_values
            call xc_put_str_elem(buf, 15, msg%string_values(i))
        end do
        do i = 1, n_string_descriptions
            call xc_put_str_elem(buf, 16, msg%string_descriptions(i))
        end do
    end subroutine variables_encode


    subroutine variables_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Variables), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (2)  ! int_names : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%int_names, tmp)
                end block
            case (3)  ! int_values : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%int_values, ok2)
            case (4)  ! int_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%int_descriptions, tmp)
                end block
            case (6)  ! bool_names : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%bool_names, tmp)
                end block
            case (7)  ! bool_values : bool
                call xc_take_packed_bool(bytes, p, hi, wt, msg%bool_values, ok2)
            case (8)  ! bool_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%bool_descriptions, tmp)
                end block
            case (10)  ! double_names : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%double_names, tmp)
                end block
            case (11)  ! double_values : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%double_values, ok2)
            case (12)  ! double_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%double_descriptions, tmp)
                end block
            case (14)  ! string_names : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%string_names, tmp)
                end block
            case (15)  ! string_values : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%string_values, tmp)
                end block
            case (16)  ! string_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%string_descriptions, tmp)
                end block
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine variables_parse


    subroutine variables_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Variables), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call variables_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine variables_save

    subroutine variables_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Variables), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call variables_clear(msg)
        if (buf%n > 0) then
            call variables_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine variables_load

! ---- Function (field numbers per concept.proto) ----

    subroutine function_clear(msg)
        type(Function), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%argument_types)) deallocate(msg%argument_types)
        if (allocated(msg%argument_descriptions)) deallocate(msg%argument_descriptions)
        if (allocated(msg%inputs)) deallocate(msg%inputs)
        if (allocated(msg%outputs)) deallocate(msg%outputs)
        if (allocated(msg%constants)) deallocate(msg%constants)
        if (allocated(msg%to_be_defined)) deallocate(msg%to_be_defined)
        if (allocated(msg%data)) deallocate(msg%data)
        msg%cpu_capable = .false.
        msg%gpu_capable = .false.
        msg%include_as_preprocessor = .false.
        msg%omit_from_main_loop = .false.
        msg%include_as_postprocessor = .false.
        msg%mutually_exclusive = .false.
        msg%only_once = .false.
        msg%push_front = .false.
        msg%dont_flatten = .false.
        if (allocated(msg%optional_types)) deallocate(msg%optional_types)
        if (allocated(msg%optional_descriptions)) deallocate(msg%optional_descriptions)
    end subroutine function_clear


    logical pure function function_is_empty(msg) result(empty)
        type(Function), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%argument_types)) then
            if (size(msg%argument_types) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%argument_descriptions)) then
            if (size(msg%argument_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%inputs)) then
            if (size(msg%inputs) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%outputs)) then
            if (size(msg%outputs) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%constants)) then
            if (size(msg%constants) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%to_be_defined)) then
            if (size(msg%to_be_defined) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%data)) then
            empty = .false.
            return
        end if
        if (msg%cpu_capable) then
            empty = .false.
            return
        end if
        if (msg%gpu_capable) then
            empty = .false.
            return
        end if
        if (msg%include_as_preprocessor) then
            empty = .false.
            return
        end if
        if (msg%omit_from_main_loop) then
            empty = .false.
            return
        end if
        if (msg%include_as_postprocessor) then
            empty = .false.
            return
        end if
        if (msg%mutually_exclusive) then
            empty = .false.
            return
        end if
        if (msg%only_once) then
            empty = .false.
            return
        end if
        if (msg%push_front) then
            empty = .false.
            return
        end if
        if (msg%dont_flatten) then
            empty = .false.
            return
        end if
        if (allocated(msg%optional_types)) then
            if (size(msg%optional_types) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%optional_descriptions)) then
            if (size(msg%optional_descriptions) > 0) then
                empty = .false.
                return
            end if
        end if
    end function function_is_empty


    subroutine function_append(arr, elem)
        type(Function), allocatable, intent(inout) :: arr(:)
        type(Function), intent(in) :: elem
        type(Function), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine function_append


    subroutine function_encode(msg, buf)
        type(Function), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_argument_types
        integer :: n_argument_descriptions
        integer :: n_inputs
        integer :: n_outputs
        integer :: n_constants
        integer :: n_to_be_defined
        integer :: n_data
        integer :: n_optional_types
        integer :: n_optional_descriptions
        n_argument_types = 0
        if (allocated(msg%argument_types)) n_argument_types = size(msg%argument_types)
        n_argument_descriptions = 0
        if (allocated(msg%argument_descriptions)) n_argument_descriptions = size(msg%argument_descriptions)
        n_inputs = 0
        if (allocated(msg%inputs)) n_inputs = size(msg%inputs)
        n_outputs = 0
        if (allocated(msg%outputs)) n_outputs = size(msg%outputs)
        n_constants = 0
        if (allocated(msg%constants)) n_constants = size(msg%constants)
        n_to_be_defined = 0
        if (allocated(msg%to_be_defined)) n_to_be_defined = size(msg%to_be_defined)
        n_data = 0
        if (allocated(msg%data)) n_data = size(msg%data)
        n_optional_types = 0
        if (allocated(msg%optional_types)) n_optional_types = size(msg%optional_types)
        n_optional_descriptions = 0
        if (allocated(msg%optional_descriptions)) n_optional_descriptions = size(msg%optional_descriptions)
        call xc_put_str_field(buf, 1, msg%name)
        do i = 1, n_argument_types
            call xc_put_str_elem(buf, 2, msg%argument_types(i))
        end do
        do i = 1, n_argument_descriptions
            call xc_put_str_elem(buf, 3, msg%argument_descriptions(i))
        end do
        do i = 1, n_inputs
            call xc_put_str_elem(buf, 4, msg%inputs(i))
        end do
        do i = 1, n_outputs
            call xc_put_str_elem(buf, 5, msg%outputs(i))
        end do
        do i = 1, n_constants
            call xc_put_str_elem(buf, 6, msg%constants(i))
        end do
        do i = 1, n_to_be_defined
            call xc_put_str_elem(buf, 7, msg%to_be_defined(i))
        end do
        if (allocated(msg%data)) then
            do i = 1, n_data
                call xc_buf_reset(sb)
                call vector64_encode(msg%data(i), sb)
                call xc_put_msg_field(buf, 8, sb)
            end do
        end if
        call xc_put_bool_field(buf, 10, msg%cpu_capable)
        call xc_put_bool_field(buf, 11, msg%gpu_capable)
        call xc_put_bool_field(buf, 12, msg%include_as_preprocessor)
        call xc_put_bool_field(buf, 13, msg%omit_from_main_loop)
        call xc_put_bool_field(buf, 14, msg%include_as_postprocessor)
        call xc_put_bool_field(buf, 15, msg%mutually_exclusive)
        call xc_put_bool_field(buf, 16, msg%only_once)
        call xc_put_bool_field(buf, 17, msg%push_front)
        call xc_put_bool_field(buf, 18, msg%dont_flatten)
        do i = 1, n_optional_types
            call xc_put_str_elem(buf, 20, msg%optional_types(i))
        end do
        do i = 1, n_optional_descriptions
            call xc_put_str_elem(buf, 21, msg%optional_descriptions(i))
        end do
    end subroutine function_encode


    subroutine function_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Function), intent(inout) :: msg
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
            case (2)  ! argument_types : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%argument_types, tmp)
                end block
            case (3)  ! argument_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%argument_descriptions, tmp)
                end block
            case (4)  ! inputs : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%inputs, tmp)
                end block
            case (5)  ! outputs : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%outputs, tmp)
                end block
            case (6)  ! constants : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%constants, tmp)
                end block
            case (7)  ! to_be_defined : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%to_be_defined, tmp)
                end block
            case (8)  ! data : repeated Vector64
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Vector64) :: elem
                        logical :: oko
                        call vector64_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call vector64_append(msg%data, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (10)  ! cpu_capable : bool
                call xc_take_bool(bytes, p, hi, wt, msg%cpu_capable, ok2)
            case (11)  ! gpu_capable : bool
                call xc_take_bool(bytes, p, hi, wt, msg%gpu_capable, ok2)
            case (12)  ! include_as_preprocessor : bool
                call xc_take_bool(bytes, p, hi, wt, msg%include_as_preprocessor, ok2)
            case (13)  ! omit_from_main_loop : bool
                call xc_take_bool(bytes, p, hi, wt, msg%omit_from_main_loop, ok2)
            case (14)  ! include_as_postprocessor : bool
                call xc_take_bool(bytes, p, hi, wt, msg%include_as_postprocessor, ok2)
            case (15)  ! mutually_exclusive : bool
                call xc_take_bool(bytes, p, hi, wt, msg%mutually_exclusive, ok2)
            case (16)  ! only_once : bool
                call xc_take_bool(bytes, p, hi, wt, msg%only_once, ok2)
            case (17)  ! push_front : bool
                call xc_take_bool(bytes, p, hi, wt, msg%push_front, ok2)
            case (18)  ! dont_flatten : bool
                call xc_take_bool(bytes, p, hi, wt, msg%dont_flatten, ok2)
            case (20)  ! optional_types : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%optional_types, tmp)
                end block
            case (21)  ! optional_descriptions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%optional_descriptions, tmp)
                end block
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine function_parse


    subroutine function_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Function), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call function_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine function_save

    subroutine function_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Function), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call function_clear(msg)
        if (buf%n > 0) then
            call function_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine function_load

! ---- Command (field numbers per concept.proto) ----

    subroutine command_clear(msg)
        type(Command), intent(inout) :: msg
        call function_clear(msg%function)
        msg%args_are_set = .false.
        msg%is_ready = .false.
        msg%exec_count = 0_int64
        msg%simd_size = 0_int64
        msg%version = 0_int64
        msg%id = 0_int64
        msg%n_kernel = 0_int64
        msg%progress = 0.0_real32
        if (allocated(msg%msg)) deallocate(msg%msg)
        call record64_clear(msg%data)
        if (associated(msg%before)) deallocate(msg%before)
        if (associated(msg%after)) deallocate(msg%after)
        msg%region_type = 0
        msg%region_id = 0
    end subroutine command_clear


    logical pure function command_is_empty(msg) result(empty)
        type(Command), intent(in) :: msg
        empty = .true.
        if (.not. function_is_empty(msg%function)) then
            empty = .false.
            return
        end if
        if (msg%args_are_set) then
            empty = .false.
            return
        end if
        if (msg%is_ready) then
            empty = .false.
            return
        end if
        if (msg%exec_count /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%simd_size /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%version /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%id /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%n_kernel /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%progress /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%msg) > 0) then
            empty = .false.
            return
        end if
        if (.not. record64_is_empty(msg%data)) then
            empty = .false.
            return
        end if
        if (associated(msg%before)) then
            empty = .false.
            return
        end if
        if (associated(msg%after)) then
            empty = .false.
            return
        end if
        if (msg%region_type /= 0) then
            empty = .false.
            return
        end if
        if (msg%region_id /= 0) then
            empty = .false.
            return
        end if
    end function command_is_empty


    subroutine command_append(arr, elem)
        type(Command), allocatable, intent(inout) :: arr(:)
        type(Command), intent(in) :: elem
        type(Command), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine command_append


    subroutine command_append_ptr(arr, elem)
        type(Command), pointer :: arr(:)
        type(Command), intent(in) :: elem
        type(Command), pointer :: grown(:)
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
    end subroutine command_append_ptr


    recursive subroutine command_encode(msg, buf)
        type(Command), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_before
        integer :: n_after
        n_before = 0
        if (associated(msg%before)) n_before = size(msg%before)
        n_after = 0
        if (associated(msg%after)) n_after = size(msg%after)
        if (.not. function_is_empty(msg%function)) then
            call xc_buf_reset(sb)
            call function_encode(msg%function, sb)
            call xc_put_msg_field(buf, 1, sb)
        end if
        call xc_put_bool_field(buf, 2, msg%args_are_set)
        call xc_put_bool_field(buf, 3, msg%is_ready)
        call xc_put_u64_field(buf, 4, msg%exec_count)
        call xc_put_u64_field(buf, 5, msg%simd_size)
        call xc_put_u64_field(buf, 6, msg%version)
        call xc_put_i64_field(buf, 7, msg%id)
        call xc_put_u64_field(buf, 8, msg%n_kernel)
        call xc_put_f32_field(buf, 9, msg%progress)
        call xc_put_str_field(buf, 10, msg%msg)
        if (.not. record64_is_empty(msg%data)) then
            call xc_buf_reset(sb)
            call record64_encode(msg%data, sb)
            call xc_put_msg_field(buf, 12, sb)
        end if
        if (associated(msg%before)) then
            do i = 1, n_before
                call xc_buf_reset(sb)
                call command_encode(msg%before(i), sb)
                call xc_put_msg_field(buf, 13, sb)
            end do
        end if
        if (associated(msg%after)) then
            do i = 1, n_after
                call xc_buf_reset(sb)
                call command_encode(msg%after(i), sb)
                call xc_put_msg_field(buf, 14, sb)
            end do
        end if
        call xc_put_u32_field(buf, 15, msg%region_type)
        call xc_put_i32_field(buf, 16, msg%region_id)
    end subroutine command_encode


    recursive subroutine command_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Command), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! function : Function
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call function_parse(bytes, tlo, thi, msg%function, ok2)
            case (2)  ! args_are_set : bool
                call xc_take_bool(bytes, p, hi, wt, msg%args_are_set, ok2)
            case (3)  ! is_ready : bool
                call xc_take_bool(bytes, p, hi, wt, msg%is_ready, ok2)
            case (4)  ! exec_count : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%exec_count, ok2)
            case (5)  ! simd_size : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%simd_size, ok2)
            case (6)  ! version : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%version, ok2)
            case (7)  ! id : int64
                call xc_take_i64(bytes, p, hi, wt, msg%id, ok2)
            case (8)  ! n_kernel : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%n_kernel, ok2)
            case (9)  ! progress : float
                call xc_take_f32(bytes, p, hi, wt, msg%progress, ok2)
            case (10)  ! msg : string
                call xc_take_str(bytes, p, hi, wt, msg%msg, ok2)
            case (12)  ! data : Record64
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call record64_parse(bytes, tlo, thi, msg%data, ok2)
            case (13)  ! before : repeated Command
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Command) :: elem
                        logical :: oko
                        call command_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call command_append_ptr(msg%before, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (14)  ! after : repeated Command
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Command) :: elem
                        logical :: oko
                        call command_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call command_append_ptr(msg%after, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (15)  ! region_type : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%region_type, ok2)
            case (16)  ! region_id : int32
                call xc_take_i32(bytes, p, hi, wt, msg%region_id, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine command_parse


    subroutine command_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Command), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call command_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine command_save

    subroutine command_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Command), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call command_clear(msg)
        if (buf%n > 0) then
            call command_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine command_load

! ---- Script (field numbers per concept.proto) ----

    subroutine script_clear(msg)
        type(Script), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%msg)) deallocate(msg%msg)
        if (allocated(msg%source_code)) deallocate(msg%source_code)
        msg%uid = 0_int64
        msg%device = 0
        msg%status = 0
        msg%order = 0
        msg%progress = 0.0_real32
        call variables_clear(msg%variables)
        if (allocated(msg%sequence)) deallocate(msg%sequence)
        if (associated(msg%before)) deallocate(msg%before)
        if (associated(msg%after)) deallocate(msg%after)
    end subroutine script_clear


    logical pure function script_is_empty(msg) result(empty)
        type(Script), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%msg) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%source_code) > 0) then
            empty = .false.
            return
        end if
        if (msg%uid /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%device /= 0) then
            empty = .false.
            return
        end if
        if (msg%status /= 0) then
            empty = .false.
            return
        end if
        if (msg%order /= 0) then
            empty = .false.
            return
        end if
        if (msg%progress /= 0.0_real32) then
            empty = .false.
            return
        end if
        if (.not. variables_is_empty(msg%variables)) then
            empty = .false.
            return
        end if
        if (allocated(msg%sequence)) then
            empty = .false.
            return
        end if
        if (associated(msg%before)) then
            empty = .false.
            return
        end if
        if (associated(msg%after)) then
            empty = .false.
            return
        end if
    end function script_is_empty


    subroutine script_append(arr, elem)
        type(Script), allocatable, intent(inout) :: arr(:)
        type(Script), intent(in) :: elem
        type(Script), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine script_append


    subroutine script_append_ptr(arr, elem)
        type(Script), pointer :: arr(:)
        type(Script), intent(in) :: elem
        type(Script), pointer :: grown(:)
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
    end subroutine script_append_ptr


    recursive subroutine script_encode(msg, buf)
        type(Script), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_sequence
        n_sequence = 0
        if (allocated(msg%sequence)) n_sequence = size(msg%sequence)
        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_str_field(buf, 2, msg%msg)
        call xc_put_str_field(buf, 3, msg%source_code)
        call xc_put_i64_field(buf, 4, msg%uid)
        call xc_put_u32_field(buf, 5, msg%device)
        call xc_put_u32_field(buf, 6, msg%status)
        call xc_put_u32_field(buf, 7, msg%order)
        call xc_put_f32_field(buf, 8, msg%progress)
        if (.not. variables_is_empty(msg%variables)) then
            call xc_buf_reset(sb)
            call variables_encode(msg%variables, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        if (allocated(msg%sequence)) then
            do i = 1, n_sequence
                call xc_buf_reset(sb)
                call command_encode(msg%sequence(i), sb)
                call xc_put_msg_field(buf, 12, sb)
            end do
        end if
        if (associated(msg%before)) then
            call xc_buf_reset(sb)
            call script_encode(msg%before, sb)
            call xc_put_msg_field(buf, 14, sb)
        end if
        if (associated(msg%after)) then
            call xc_buf_reset(sb)
            call script_encode(msg%after, sb)
            call xc_put_msg_field(buf, 15, sb)
        end if
    end subroutine script_encode


    recursive subroutine script_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Script), intent(inout) :: msg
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
            case (2)  ! msg : string
                call xc_take_str(bytes, p, hi, wt, msg%msg, ok2)
            case (3)  ! source_code : string
                call xc_take_str(bytes, p, hi, wt, msg%source_code, ok2)
            case (4)  ! uid : int64
                call xc_take_i64(bytes, p, hi, wt, msg%uid, ok2)
            case (5)  ! device : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%device, ok2)
            case (6)  ! status : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%status, ok2)
            case (7)  ! order : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%order, ok2)
            case (8)  ! progress : float
                call xc_take_f32(bytes, p, hi, wt, msg%progress, ok2)
            case (10)  ! variables : Variables
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call variables_parse(bytes, tlo, thi, msg%variables, ok2)
            case (12)  ! sequence : repeated Command
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Command) :: elem
                        logical :: oko
                        call command_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call command_append(msg%sequence, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (14)  ! before : Script
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    if (.not. associated(msg%before)) allocate(msg%before)
                    call script_parse(bytes, tlo, thi, msg%before, ok2)
                end if
            case (15)  ! after : Script
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    if (.not. associated(msg%after)) allocate(msg%after)
                    call script_parse(bytes, tlo, thi, msg%after, ok2)
                end if
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine script_parse


    subroutine script_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Script), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call script_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine script_save

    subroutine script_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Script), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call script_clear(msg)
        if (buf%n > 0) then
            call script_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine script_load

! ---- Model (field numbers per concept.proto) ----

    subroutine model_clear(msg)
        type(Model), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%dofs)) deallocate(msg%dofs)
        if (allocated(msg%algorithms)) deallocate(msg%algorithms)
        if (allocated(msg%available_outputs)) deallocate(msg%available_outputs)
        if (allocated(msg%extra_properties)) deallocate(msg%extra_properties)
        if (allocated(msg%compatible_conditions)) deallocate(msg%compatible_conditions)
        if (associated(msg%sub_models)) deallocate(msg%sub_models)
        call record64_clear(msg%default_data)
        if (allocated(msg%rules)) deallocate(msg%rules)
        if (allocated(msg%mutex_stack)) deallocate(msg%mutex_stack)
        call sparsematrix_clear(msg%markov_matrix)
    end subroutine model_clear


    logical pure function model_is_empty(msg) result(empty)
        type(Model), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%dofs)) then
            if (size(msg%dofs) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%algorithms)) then
            if (size(msg%algorithms) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%available_outputs)) then
            if (size(msg%available_outputs) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%extra_properties)) then
            if (size(msg%extra_properties) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%compatible_conditions)) then
            if (size(msg%compatible_conditions) > 0) then
                empty = .false.
                return
            end if
        end if
        if (associated(msg%sub_models)) then
            empty = .false.
            return
        end if
        if (.not. record64_is_empty(msg%default_data)) then
            empty = .false.
            return
        end if
        if (allocated(msg%rules)) then
            empty = .false.
            return
        end if
        if (allocated(msg%mutex_stack)) then
            empty = .false.
            return
        end if
        if (.not. sparsematrix_is_empty(msg%markov_matrix)) then
            empty = .false.
            return
        end if
    end function model_is_empty


    subroutine model_append(arr, elem)
        type(Model), allocatable, intent(inout) :: arr(:)
        type(Model), intent(in) :: elem
        type(Model), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine model_append


    subroutine model_append_ptr(arr, elem)
        type(Model), pointer :: arr(:)
        type(Model), intent(in) :: elem
        type(Model), pointer :: grown(:)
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
    end subroutine model_append_ptr


    recursive subroutine model_encode(msg, buf)
        type(Model), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_dofs
        integer :: n_algorithms
        integer :: n_available_outputs
        integer :: n_extra_properties
        integer :: n_compatible_conditions
        integer :: n_sub_models
        integer :: n_rules
        integer :: n_mutex_stack
        n_dofs = 0
        if (allocated(msg%dofs)) n_dofs = size(msg%dofs)
        n_algorithms = 0
        if (allocated(msg%algorithms)) n_algorithms = size(msg%algorithms)
        n_available_outputs = 0
        if (allocated(msg%available_outputs)) n_available_outputs = size(msg%available_outputs)
        n_extra_properties = 0
        if (allocated(msg%extra_properties)) n_extra_properties = size(msg%extra_properties)
        n_compatible_conditions = 0
        if (allocated(msg%compatible_conditions)) n_compatible_conditions = size(msg%compatible_conditions)
        n_sub_models = 0
        if (associated(msg%sub_models)) n_sub_models = size(msg%sub_models)
        n_rules = 0
        if (allocated(msg%rules)) n_rules = size(msg%rules)
        n_mutex_stack = 0
        if (allocated(msg%mutex_stack)) n_mutex_stack = size(msg%mutex_stack)
        call xc_put_str_field(buf, 1, msg%name)
        do i = 1, n_dofs
            call xc_put_str_elem(buf, 3, msg%dofs(i))
        end do
        do i = 1, n_algorithms
            call xc_put_str_elem(buf, 4, msg%algorithms(i))
        end do
        do i = 1, n_available_outputs
            call xc_put_str_elem(buf, 5, msg%available_outputs(i))
        end do
        do i = 1, n_extra_properties
            call xc_put_str_elem(buf, 6, msg%extra_properties(i))
        end do
        do i = 1, n_compatible_conditions
            call xc_put_str_elem(buf, 7, msg%compatible_conditions(i))
        end do
        if (associated(msg%sub_models)) then
            do i = 1, n_sub_models
                call xc_buf_reset(sb)
                call model_encode(msg%sub_models(i), sb)
                call xc_put_msg_field(buf, 9, sb)
            end do
        end if
        if (.not. record64_is_empty(msg%default_data)) then
            call xc_buf_reset(sb)
            call record64_encode(msg%default_data, sb)
            call xc_put_msg_field(buf, 10, sb)
        end if
        if (allocated(msg%rules)) then
            do i = 1, n_rules
                call xc_buf_reset(sb)
                call rule_encode(msg%rules(i), sb)
                call xc_put_msg_field(buf, 11, sb)
            end do
        end if
        if (allocated(msg%mutex_stack)) then
            do i = 1, n_mutex_stack
                call xc_buf_reset(sb)
                call rule_encode(msg%mutex_stack(i), sb)
                call xc_put_msg_field(buf, 12, sb)
            end do
        end if
        if (.not. sparsematrix_is_empty(msg%markov_matrix)) then
            call xc_buf_reset(sb)
            call sparsematrix_encode(msg%markov_matrix, sb)
            call xc_put_msg_field(buf, 15, sb)
        end if
    end subroutine model_encode


    recursive subroutine model_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Model), intent(inout) :: msg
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
            case (3)  ! dofs : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%dofs, tmp)
                end block
            case (4)  ! algorithms : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%algorithms, tmp)
                end block
            case (5)  ! available_outputs : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%available_outputs, tmp)
                end block
            case (6)  ! extra_properties : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%extra_properties, tmp)
                end block
            case (7)  ! compatible_conditions : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%compatible_conditions, tmp)
                end block
            case (9)  ! sub_models : repeated Model
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Model) :: elem
                        logical :: oko
                        call model_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call model_append_ptr(msg%sub_models, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (10)  ! default_data : Record64
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call record64_parse(bytes, tlo, thi, msg%default_data, ok2)
            case (11)  ! rules : repeated Rule
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Rule) :: elem
                        logical :: oko
                        call rule_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call rule_append(msg%rules, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (12)  ! mutex_stack : repeated Rule
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Rule) :: elem
                        logical :: oko
                        call rule_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call rule_append(msg%mutex_stack, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (15)  ! markov_matrix : SparseMatrix
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call sparsematrix_parse(bytes, tlo, thi, msg%markov_matrix, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine model_parse


    subroutine model_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Model), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call model_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine model_save

    subroutine model_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Model), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call model_clear(msg)
        if (buf%n > 0) then
            call model_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine model_load

! ---- Coupling (field numbers per concept.proto) ----

    subroutine coupling_clear(msg)
        type(Coupling), intent(inout) :: msg
        if (allocated(msg%source_system)) deallocate(msg%source_system)
        if (allocated(msg%target_system)) deallocate(msg%target_system)
        msg%source_uid = 0_int64
        msg%target_uid = 0_int64
        call zone_clear(msg%source_region)
        call zone_clear(msg%target_region)
        msg%sampling_mode = 0
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%dofs)) deallocate(msg%dofs)
        call representation_clear(msg%representation)
        msg%enabled = .false.
        msg%forward = .false.
        msg%reverse = .false.
    end subroutine coupling_clear


    logical pure function coupling_is_empty(msg) result(empty)
        type(Coupling), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%source_system) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%target_system) > 0) then
            empty = .false.
            return
        end if
        if (msg%source_uid /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%target_uid /= 0_int64) then
            empty = .false.
            return
        end if
        if (.not. zone_is_empty(msg%source_region)) then
            empty = .false.
            return
        end if
        if (.not. zone_is_empty(msg%target_region)) then
            empty = .false.
            return
        end if
        if (msg%sampling_mode /= 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%dofs)) then
            if (size(msg%dofs) > 0) then
                empty = .false.
                return
            end if
        end if
        if (.not. representation_is_empty(msg%representation)) then
            empty = .false.
            return
        end if
        if (msg%enabled) then
            empty = .false.
            return
        end if
        if (msg%forward) then
            empty = .false.
            return
        end if
        if (msg%reverse) then
            empty = .false.
            return
        end if
    end function coupling_is_empty


    subroutine coupling_append(arr, elem)
        type(Coupling), allocatable, intent(inout) :: arr(:)
        type(Coupling), intent(in) :: elem
        type(Coupling), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine coupling_append


    subroutine coupling_encode(msg, buf)
        type(Coupling), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_dofs
        n_dofs = 0
        if (allocated(msg%dofs)) n_dofs = size(msg%dofs)
        call xc_put_str_field(buf, 1, msg%source_system)
        call xc_put_str_field(buf, 2, msg%target_system)
        call xc_put_i64_field(buf, 3, msg%source_uid)
        call xc_put_i64_field(buf, 4, msg%target_uid)
        if (.not. zone_is_empty(msg%source_region)) then
            call xc_buf_reset(sb)
            call zone_encode(msg%source_region, sb)
            call xc_put_msg_field(buf, 5, sb)
        end if
        if (.not. zone_is_empty(msg%target_region)) then
            call xc_buf_reset(sb)
            call zone_encode(msg%target_region, sb)
            call xc_put_msg_field(buf, 6, sb)
        end if
        call xc_put_u32_field(buf, 9, msg%sampling_mode)
        call xc_put_str_field(buf, 10, msg%name)
        do i = 1, n_dofs
            call xc_put_str_elem(buf, 11, msg%dofs(i))
        end do
        if (.not. representation_is_empty(msg%representation)) then
            call xc_buf_reset(sb)
            call representation_encode(msg%representation, sb)
            call xc_put_msg_field(buf, 12, sb)
        end if
        call xc_put_bool_field(buf, 13, msg%enabled)
        call xc_put_bool_field(buf, 14, msg%forward)
        call xc_put_bool_field(buf, 15, msg%reverse)
    end subroutine coupling_encode


    subroutine coupling_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Coupling), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! source_system : string
                call xc_take_str(bytes, p, hi, wt, msg%source_system, ok2)
            case (2)  ! target_system : string
                call xc_take_str(bytes, p, hi, wt, msg%target_system, ok2)
            case (3)  ! source_uid : int64
                call xc_take_i64(bytes, p, hi, wt, msg%source_uid, ok2)
            case (4)  ! target_uid : int64
                call xc_take_i64(bytes, p, hi, wt, msg%target_uid, ok2)
            case (5)  ! source_region : Zone
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call zone_parse(bytes, tlo, thi, msg%source_region, ok2)
            case (6)  ! target_region : Zone
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call zone_parse(bytes, tlo, thi, msg%target_region, ok2)
            case (9)  ! sampling_mode : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%sampling_mode, ok2)
            case (10)  ! name : string
                call xc_take_str(bytes, p, hi, wt, msg%name, ok2)
            case (11)  ! dofs : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%dofs, tmp)
                end block
            case (12)  ! representation : Representation
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call representation_parse(bytes, tlo, thi, msg%representation, ok2)
            case (13)  ! enabled : bool
                call xc_take_bool(bytes, p, hi, wt, msg%enabled, ok2)
            case (14)  ! forward : bool
                call xc_take_bool(bytes, p, hi, wt, msg%forward, ok2)
            case (15)  ! reverse : bool
                call xc_take_bool(bytes, p, hi, wt, msg%reverse, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine coupling_parse


    subroutine coupling_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Coupling), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call coupling_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine coupling_save

    subroutine coupling_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Coupling), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call coupling_clear(msg)
        if (buf%n > 0) then
            call coupling_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine coupling_load

! ---- System (field numbers per concept.proto) ----

    subroutine system_clear(msg)
        type(System), intent(inout) :: msg
        call meta_clear(msg%meta)
        if (allocated(msg%script)) deallocate(msg%script)
        if (allocated(msg%local_transform)) deallocate(msg%local_transform)
        if (allocated(msg%local_rate)) deallocate(msg%local_rate)
        if (allocated(msg%local_accel)) deallocate(msg%local_accel)
        if (allocated(msg%children)) deallocate(msg%children)
        if (allocated(msg%referenced_files)) deallocate(msg%referenced_files)
        if (allocated(msg%embedded_files)) deallocate(msg%embedded_files)
        if (allocated(msg%notes)) deallocate(msg%notes)
        if (allocated(msg%couplings)) deallocate(msg%couplings)
        if (allocated(msg%models)) deallocate(msg%models)
        call record64_clear(msg%physical_constants)
        if (allocated(msg%conditions)) deallocate(msg%conditions)
    end subroutine system_clear


    logical pure function system_is_empty(msg) result(empty)
        type(System), intent(in) :: msg
        empty = .true.
        if (.not. meta_is_empty(msg%meta)) then
            empty = .false.
            return
        end if
        if (allocated(msg%script)) then
            empty = .false.
            return
        end if
        if (allocated(msg%local_transform)) then
            if (size(msg%local_transform) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%local_rate)) then
            if (size(msg%local_rate) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%local_accel)) then
            if (size(msg%local_accel) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%children)) then
            if (size(msg%children) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%referenced_files)) then
            if (size(msg%referenced_files) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%embedded_files)) then
            empty = .false.
            return
        end if
        if (allocated(msg%notes)) then
            if (size(msg%notes) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%couplings)) then
            empty = .false.
            return
        end if
        if (allocated(msg%models)) then
            empty = .false.
            return
        end if
        if (.not. record64_is_empty(msg%physical_constants)) then
            empty = .false.
            return
        end if
        if (allocated(msg%conditions)) then
            empty = .false.
            return
        end if
    end function system_is_empty


    subroutine system_append(arr, elem)
        type(System), allocatable, intent(inout) :: arr(:)
        type(System), intent(in) :: elem
        type(System), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine system_append


    subroutine system_encode(msg, buf)
        type(System), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_script
        integer :: n_children
        integer :: n_referenced_files
        integer :: n_embedded_files
        integer :: n_notes
        integer :: n_couplings
        integer :: n_models
        integer :: n_conditions
        n_script = 0
        if (allocated(msg%script)) n_script = size(msg%script)
        n_children = 0
        if (allocated(msg%children)) n_children = size(msg%children)
        n_referenced_files = 0
        if (allocated(msg%referenced_files)) n_referenced_files = size(msg%referenced_files)
        n_embedded_files = 0
        if (allocated(msg%embedded_files)) n_embedded_files = size(msg%embedded_files)
        n_notes = 0
        if (allocated(msg%notes)) n_notes = size(msg%notes)
        n_couplings = 0
        if (allocated(msg%couplings)) n_couplings = size(msg%couplings)
        n_models = 0
        if (allocated(msg%models)) n_models = size(msg%models)
        n_conditions = 0
        if (allocated(msg%conditions)) n_conditions = size(msg%conditions)
        if (.not. meta_is_empty(msg%meta)) then
            call xc_buf_reset(sb)
            call meta_encode(msg%meta, sb)
            call xc_put_msg_field(buf, 1, sb)
        end if
        if (allocated(msg%script)) then
            do i = 1, n_script
                call xc_buf_reset(sb)
                call script_encode(msg%script(i), sb)
                call xc_put_msg_field(buf, 2, sb)
            end do
        end if
        if (allocated(msg%local_transform)) call xc_put_packed_f64_field(buf, 3, msg%local_transform)
        if (allocated(msg%local_rate)) call xc_put_packed_f64_field(buf, 4, msg%local_rate)
        if (allocated(msg%local_accel)) call xc_put_packed_f64_field(buf, 5, msg%local_accel)
        do i = 1, n_children
            call xc_put_str_elem(buf, 6, msg%children(i))
        end do
        do i = 1, n_referenced_files
            call xc_put_str_elem(buf, 7, msg%referenced_files(i))
        end do
        if (allocated(msg%embedded_files)) then
            do i = 1, n_embedded_files
                call xc_buf_reset(sb)
                call file_encode(msg%embedded_files(i), sb)
                call xc_put_msg_field(buf, 8, sb)
            end do
        end if
        do i = 1, n_notes
            call xc_put_str_elem(buf, 9, msg%notes(i))
        end do
        if (allocated(msg%couplings)) then
            do i = 1, n_couplings
                call xc_buf_reset(sb)
                call coupling_encode(msg%couplings(i), sb)
                call xc_put_msg_field(buf, 10, sb)
            end do
        end if
        if (allocated(msg%models)) then
            do i = 1, n_models
                call xc_buf_reset(sb)
                call model_encode(msg%models(i), sb)
                call xc_put_msg_field(buf, 11, sb)
            end do
        end if
        if (.not. record64_is_empty(msg%physical_constants)) then
            call xc_buf_reset(sb)
            call record64_encode(msg%physical_constants, sb)
            call xc_put_msg_field(buf, 12, sb)
        end if
        if (allocated(msg%conditions)) then
            do i = 1, n_conditions
                call xc_buf_reset(sb)
                call command_encode(msg%conditions(i), sb)
                call xc_put_msg_field(buf, 13, sb)
            end do
        end if
    end subroutine system_encode


    subroutine system_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(System), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! meta : Meta
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call meta_parse(bytes, tlo, thi, msg%meta, ok2)
            case (2)  ! script : repeated Script
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Script) :: elem
                        logical :: oko
                        call script_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call script_append(msg%script, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (3)  ! local_transform : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%local_transform, ok2)
            case (4)  ! local_rate : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%local_rate, ok2)
            case (5)  ! local_accel : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%local_accel, ok2)
            case (6)  ! children : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%children, tmp)
                end block
            case (7)  ! referenced_files : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%referenced_files, tmp)
                end block
            case (8)  ! embedded_files : repeated File
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(File) :: elem
                        logical :: oko
                        call file_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call file_append(msg%embedded_files, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (9)  ! notes : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%notes, tmp)
                end block
            case (10)  ! couplings : repeated Coupling
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Coupling) :: elem
                        logical :: oko
                        call coupling_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call coupling_append(msg%couplings, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (11)  ! models : repeated Model
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Model) :: elem
                        logical :: oko
                        call model_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call model_append(msg%models, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (12)  ! physical_constants : Record64
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call record64_parse(bytes, tlo, thi, msg%physical_constants, ok2)
            case (13)  ! conditions : repeated Command
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Command) :: elem
                        logical :: oko
                        call command_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call command_append(msg%conditions, elem)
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
    end subroutine system_parse


    subroutine system_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(System), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call system_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine system_save

    subroutine system_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(System), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call system_clear(msg)
        if (buf%n > 0) then
            call system_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine system_load

end module xc_concept