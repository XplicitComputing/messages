!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: vector.proto                                  !
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--

module xc_vector
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_wire
    implicit none
    private

    public :: File, DirentNode, Revision, Extrema, Vector32, Vector64, SparseMatrix, Rule, &
    Record64, UIndices, Elements
    public :: file_clear, file_is_empty, file_append, file_encode, file_parse, file_save, &
    file_load, direntnode_clear, direntnode_is_empty, direntnode_append, direntnode_encode, &
    direntnode_parse, direntnode_save, direntnode_load, direntnode_append_ptr, revision_clear, &
    revision_is_empty, revision_append, revision_encode, revision_parse, revision_save, &
    revision_load, extrema_clear, extrema_is_empty, extrema_append, extrema_encode, &
    extrema_parse, extrema_save, extrema_load, vector32_clear, vector32_is_empty, &
    vector32_append, vector32_encode, vector32_parse, vector32_save, vector32_load, &
    vector64_clear, vector64_is_empty, vector64_append, vector64_encode, vector64_parse, &
    vector64_save, vector64_load, sparsematrix_clear, sparsematrix_is_empty, sparsematrix_append, &
    sparsematrix_encode, sparsematrix_parse, sparsematrix_save, sparsematrix_load, rule_clear, &
    rule_is_empty, rule_append, rule_encode, rule_parse, rule_save, rule_load, record64_clear, &
    record64_is_empty, record64_append, record64_encode, record64_parse, record64_save, &
    record64_load, uindices_clear, uindices_is_empty, uindices_append, uindices_encode, &
    uindices_parse, uindices_save, uindices_load, elements_clear, elements_is_empty, &
    elements_append, elements_encode, elements_parse, elements_save, elements_load

! ------------------------------------------------------------------
!  message types (field layout mirrors the proto definition)
! ------------------------------------------------------------------
    type, public :: File
        character(len=:), allocatable :: name
        character(len=:), allocatable :: payload
        logical :: is_local = .false.
        logical :: is_exported = .false.
        integer(int64) :: time_created = 0_int64
        integer(int64) :: time_modified = 0_int64
    end type File

    type, public :: DirentNode
        character(len=:), allocatable :: dirname
        type(xc_str), allocatable :: files(:)
        type(DirentNode), pointer :: subdirs(:) => null()  ! repeated DirentNode
    end type DirentNode

    type, public :: Revision
        integer(int64) :: major_rev = 0_int64
        integer(int64) :: minor_rev = 0_int64
    end type Revision

    type, public :: Extrema
        integer(int32) :: dims = 0
        real(real64), allocatable :: min(:)
        real(real64), allocatable :: max(:)
        logical :: is_set = .false.
        integer(int32) :: coordinate_space = 0
    end type Extrema

    type, public :: Vector32
        character(len=:), allocatable :: name
        integer(int32) :: components = 0
        logical :: interleaved = .false.
        type(Revision) :: revision  ! embedded Revision
        character(len=:), allocatable :: units
        character(len=:), allocatable :: comment
        integer(int64) :: offset = 0_int64
        real(real32), allocatable :: values(:)
        integer(int32), allocatable :: size_hint(:)
    end type Vector32

    type, public :: Vector64
        character(len=:), allocatable :: name
        integer(int32) :: components = 0
        logical :: interleaved = .false.
        type(Revision) :: revision  ! embedded Revision
        character(len=:), allocatable :: units
        character(len=:), allocatable :: comment
        integer(int64) :: offset = 0_int64
        real(real64), allocatable :: values(:)
        integer(int32), allocatable :: size_hint(:)
    end type Vector64

    type, public :: SparseMatrix
        character(len=:), allocatable :: name
        integer(int32), allocatable :: size_hint(:)
        integer(int32), allocatable :: indices(:)
        real(real64), allocatable :: values(:)
        type(Extrema) :: bounds  ! embedded Extrema
    end type SparseMatrix

    type, public :: Rule
        character(len=:), allocatable :: pk
        integer(int32) :: op = 0
        real(real64) :: value = 0.0_real64
        type(xc_str), allocatable :: algorithms(:)
        integer(int32), allocatable :: failed_nodes(:)
        real(real64), allocatable :: failed_values(:)
    end type Rule

    type, public :: Record64
        character(len=:), allocatable :: name
        character(len=:), allocatable :: owner
        type(Revision) :: revision  ! embedded Revision
        integer(int32) :: length_units = 0
        type(Rule), allocatable :: requirements(:)  ! repeated Rule
        type(Vector64), allocatable :: data(:)  ! repeated Vector64
        type(SparseMatrix), allocatable :: matrix(:)  ! repeated SparseMatrix
    end type Record64

    type, public :: UIndices
        character(len=:), allocatable :: name
        integer(int32) :: components = 0
        logical :: interleaved = .false.
        type(Revision) :: revision  ! embedded Revision
        integer(int64) :: offset = 0_int64
        integer(int32), allocatable :: values(:)
    end type UIndices

    type, public :: Elements
        integer(int32), allocatable :: element_indices(:)
        integer(int32), allocatable :: element_types(:)
        integer(int32), allocatable :: element_ids(:)
        integer(int32), allocatable :: node_indices(:)
        real(real64), allocatable :: element_centers(:)
        real(real64), allocatable :: element_measures(:)
    end type Elements

    contains

! ------------------------------------------------------------------
!  accessors: clear / is_empty / append / encode / parse / save / load
! ------------------------------------------------------------------
! ---- File (field numbers per vector.proto) ----

    subroutine file_clear(msg)
        type(File), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%payload)) deallocate(msg%payload)
        msg%is_local = .false.
        msg%is_exported = .false.
        msg%time_created = 0_int64
        msg%time_modified = 0_int64
    end subroutine file_clear


    logical pure function file_is_empty(msg) result(empty)
        type(File), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%payload) > 0) then
            empty = .false.
            return
        end if
        if (msg%is_local) then
            empty = .false.
            return
        end if
        if (msg%is_exported) then
            empty = .false.
            return
        end if
        if (msg%time_created /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%time_modified /= 0_int64) then
            empty = .false.
            return
        end if
    end function file_is_empty


    subroutine file_append(arr, elem)
        type(File), allocatable, intent(inout) :: arr(:)
        type(File), intent(in) :: elem
        type(File), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine file_append


    subroutine file_encode(msg, buf)
        type(File), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_str_field(buf, 2, msg%payload)
        call xc_put_bool_field(buf, 3, msg%is_local)
        call xc_put_bool_field(buf, 4, msg%is_exported)
        call xc_put_u64_field(buf, 10, msg%time_created)
        call xc_put_u64_field(buf, 11, msg%time_modified)
    end subroutine file_encode


    subroutine file_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(File), intent(inout) :: msg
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
            case (2)  ! payload : bytes
                call xc_take_str(bytes, p, hi, wt, msg%payload, ok2)
            case (3)  ! is_local : bool
                call xc_take_bool(bytes, p, hi, wt, msg%is_local, ok2)
            case (4)  ! is_exported : bool
                call xc_take_bool(bytes, p, hi, wt, msg%is_exported, ok2)
            case (10)  ! time_created : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%time_created, ok2)
            case (11)  ! time_modified : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%time_modified, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine file_parse


    subroutine file_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(File), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call file_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine file_save

    subroutine file_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(File), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call file_clear(msg)
        if (buf%n > 0) then
            call file_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine file_load

! ---- DirentNode (field numbers per vector.proto) ----

    subroutine direntnode_clear(msg)
        type(DirentNode), intent(inout) :: msg
        if (allocated(msg%dirname)) deallocate(msg%dirname)
        if (allocated(msg%files)) deallocate(msg%files)
        if (associated(msg%subdirs)) deallocate(msg%subdirs)
    end subroutine direntnode_clear


    logical pure function direntnode_is_empty(msg) result(empty)
        type(DirentNode), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%dirname) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%files)) then
            if (size(msg%files) > 0) then
                empty = .false.
                return
            end if
        end if
        if (associated(msg%subdirs)) then
            empty = .false.
            return
        end if
    end function direntnode_is_empty


    subroutine direntnode_append(arr, elem)
        type(DirentNode), allocatable, intent(inout) :: arr(:)
        type(DirentNode), intent(in) :: elem
        type(DirentNode), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine direntnode_append


    subroutine direntnode_append_ptr(arr, elem)
        type(DirentNode), pointer :: arr(:)
        type(DirentNode), intent(in) :: elem
        type(DirentNode), pointer :: grown(:)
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
    end subroutine direntnode_append_ptr


    recursive subroutine direntnode_encode(msg, buf)
        type(DirentNode), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_files
        integer :: n_subdirs
        n_files = 0
        if (allocated(msg%files)) n_files = size(msg%files)
        n_subdirs = 0
        if (associated(msg%subdirs)) n_subdirs = size(msg%subdirs)
        call xc_put_str_field(buf, 1, msg%dirname)
        do i = 1, n_files
            call xc_put_str_elem(buf, 2, msg%files(i))
        end do
        if (associated(msg%subdirs)) then
            do i = 1, n_subdirs
                call xc_buf_reset(sb)
                call direntnode_encode(msg%subdirs(i), sb)
                call xc_put_msg_field(buf, 3, sb)
            end do
        end if
    end subroutine direntnode_encode


    recursive subroutine direntnode_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(DirentNode), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt, tlo, thi
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! dirname : string
                call xc_take_str(bytes, p, hi, wt, msg%dirname, ok2)
            case (2)  ! files : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%files, tmp)
                end block
            case (3)  ! subdirs : repeated DirentNode
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(DirentNode) :: elem
                        logical :: oko
                        call direntnode_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call direntnode_append_ptr(msg%subdirs, elem)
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
    end subroutine direntnode_parse


    subroutine direntnode_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(DirentNode), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call direntnode_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine direntnode_save

    subroutine direntnode_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(DirentNode), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call direntnode_clear(msg)
        if (buf%n > 0) then
            call direntnode_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine direntnode_load

! ---- Revision (field numbers per vector.proto) ----

    subroutine revision_clear(msg)
        type(Revision), intent(inout) :: msg
        msg%major_rev = 0_int64
        msg%minor_rev = 0_int64
    end subroutine revision_clear


    logical pure function revision_is_empty(msg) result(empty)
        type(Revision), intent(in) :: msg
        empty = .true.
        if (msg%major_rev /= 0_int64) then
            empty = .false.
            return
        end if
        if (msg%minor_rev /= 0_int64) then
            empty = .false.
            return
        end if
    end function revision_is_empty


    subroutine revision_append(arr, elem)
        type(Revision), allocatable, intent(inout) :: arr(:)
        type(Revision), intent(in) :: elem
        type(Revision), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine revision_append


    subroutine revision_encode(msg, buf)
        type(Revision), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_u64_field(buf, 1, msg%major_rev)
        call xc_put_u64_field(buf, 2, msg%minor_rev)
    end subroutine revision_encode


    subroutine revision_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Revision), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! major_rev : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%major_rev, ok2)
            case (2)  ! minor_rev : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%minor_rev, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine revision_parse


    subroutine revision_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Revision), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call revision_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine revision_save

    subroutine revision_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Revision), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call revision_clear(msg)
        if (buf%n > 0) then
            call revision_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine revision_load

! ---- Extrema (field numbers per vector.proto) ----

    subroutine extrema_clear(msg)
        type(Extrema), intent(inout) :: msg
        msg%dims = 0
        if (allocated(msg%min)) deallocate(msg%min)
        if (allocated(msg%max)) deallocate(msg%max)
        msg%is_set = .false.
        msg%coordinate_space = 0
    end subroutine extrema_clear


    logical pure function extrema_is_empty(msg) result(empty)
        type(Extrema), intent(in) :: msg
        empty = .true.
        if (msg%dims /= 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%min)) then
            if (size(msg%min) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%max)) then
            if (size(msg%max) > 0) then
                empty = .false.
                return
            end if
        end if
        if (msg%is_set) then
            empty = .false.
            return
        end if
        if (msg%coordinate_space /= 0) then
            empty = .false.
            return
        end if
    end function extrema_is_empty


    subroutine extrema_append(arr, elem)
        type(Extrema), allocatable, intent(inout) :: arr(:)
        type(Extrema), intent(in) :: elem
        type(Extrema), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine extrema_append


    subroutine extrema_encode(msg, buf)
        type(Extrema), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        call xc_put_u32_field(buf, 1, msg%dims)
        if (allocated(msg%min)) call xc_put_packed_f64_field(buf, 2, msg%min)
        if (allocated(msg%max)) call xc_put_packed_f64_field(buf, 3, msg%max)
        call xc_put_bool_field(buf, 4, msg%is_set)
        call xc_put_u32_field(buf, 5, msg%coordinate_space)
    end subroutine extrema_encode


    subroutine extrema_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Extrema), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! dims : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%dims, ok2)
            case (2)  ! min : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%min, ok2)
            case (3)  ! max : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%max, ok2)
            case (4)  ! is_set : bool
                call xc_take_bool(bytes, p, hi, wt, msg%is_set, ok2)
            case (5)  ! coordinate_space : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%coordinate_space, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine extrema_parse


    subroutine extrema_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Extrema), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call extrema_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine extrema_save

    subroutine extrema_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Extrema), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call extrema_clear(msg)
        if (buf%n > 0) then
            call extrema_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine extrema_load

! ---- Vector32 (field numbers per vector.proto) ----

    subroutine vector32_clear(msg)
        type(Vector32), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%components = 0
        msg%interleaved = .false.
        call revision_clear(msg%revision)
        if (allocated(msg%units)) deallocate(msg%units)
        if (allocated(msg%comment)) deallocate(msg%comment)
        msg%offset = 0_int64
        if (allocated(msg%values)) deallocate(msg%values)
        if (allocated(msg%size_hint)) deallocate(msg%size_hint)
    end subroutine vector32_clear


    logical pure function vector32_is_empty(msg) result(empty)
        type(Vector32), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%components /= 0) then
            empty = .false.
            return
        end if
        if (msg%interleaved) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%units) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%comment) > 0) then
            empty = .false.
            return
        end if
        if (msg%offset /= 0_int64) then
            empty = .false.
            return
        end if
        if (allocated(msg%values)) then
            if (size(msg%values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%size_hint)) then
            if (size(msg%size_hint) > 0) then
                empty = .false.
                return
            end if
        end if
    end function vector32_is_empty


    subroutine vector32_append(arr, elem)
        type(Vector32), allocatable, intent(inout) :: arr(:)
        type(Vector32), intent(in) :: elem
        type(Vector32), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine vector32_append


    subroutine vector32_encode(msg, buf)
        type(Vector32), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_u32_field(buf, 2, msg%components)
        call xc_put_bool_field(buf, 3, msg%interleaved)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 4, sb)
        end if
        call xc_put_str_field(buf, 5, msg%units)
        call xc_put_str_field(buf, 6, msg%comment)
        call xc_put_u64_field(buf, 9, msg%offset)
        if (allocated(msg%values)) call xc_put_packed_f32_field(buf, 10, msg%values)
        if (allocated(msg%size_hint)) call xc_put_packed_u32_field(buf, 11, msg%size_hint)
    end subroutine vector32_encode


    subroutine vector32_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Vector32), intent(inout) :: msg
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
            case (2)  ! components : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%components, ok2)
            case (3)  ! interleaved : bool
                call xc_take_bool(bytes, p, hi, wt, msg%interleaved, ok2)
            case (4)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (5)  ! units : string
                call xc_take_str(bytes, p, hi, wt, msg%units, ok2)
            case (6)  ! comment : string
                call xc_take_str(bytes, p, hi, wt, msg%comment, ok2)
            case (9)  ! offset : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%offset, ok2)
            case (10)  ! values : float
                call xc_take_packed_f32(bytes, p, hi, wt, msg%values, ok2)
            case (11)  ! size_hint : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%size_hint, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine vector32_parse


    subroutine vector32_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Vector32), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call vector32_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine vector32_save

    subroutine vector32_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Vector32), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call vector32_clear(msg)
        if (buf%n > 0) then
            call vector32_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine vector32_load

! ---- Vector64 (field numbers per vector.proto) ----

    subroutine vector64_clear(msg)
        type(Vector64), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%components = 0
        msg%interleaved = .false.
        call revision_clear(msg%revision)
        if (allocated(msg%units)) deallocate(msg%units)
        if (allocated(msg%comment)) deallocate(msg%comment)
        msg%offset = 0_int64
        if (allocated(msg%values)) deallocate(msg%values)
        if (allocated(msg%size_hint)) deallocate(msg%size_hint)
    end subroutine vector64_clear


    logical pure function vector64_is_empty(msg) result(empty)
        type(Vector64), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%components /= 0) then
            empty = .false.
            return
        end if
        if (msg%interleaved) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%units) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%comment) > 0) then
            empty = .false.
            return
        end if
        if (msg%offset /= 0_int64) then
            empty = .false.
            return
        end if
        if (allocated(msg%values)) then
            if (size(msg%values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%size_hint)) then
            if (size(msg%size_hint) > 0) then
                empty = .false.
                return
            end if
        end if
    end function vector64_is_empty


    subroutine vector64_append(arr, elem)
        type(Vector64), allocatable, intent(inout) :: arr(:)
        type(Vector64), intent(in) :: elem
        type(Vector64), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine vector64_append


    subroutine vector64_encode(msg, buf)
        type(Vector64), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_u32_field(buf, 2, msg%components)
        call xc_put_bool_field(buf, 3, msg%interleaved)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 4, sb)
        end if
        call xc_put_str_field(buf, 5, msg%units)
        call xc_put_str_field(buf, 6, msg%comment)
        call xc_put_u64_field(buf, 9, msg%offset)
        if (allocated(msg%values)) call xc_put_packed_f64_field(buf, 10, msg%values)
        if (allocated(msg%size_hint)) call xc_put_packed_u32_field(buf, 11, msg%size_hint)
    end subroutine vector64_encode


    subroutine vector64_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Vector64), intent(inout) :: msg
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
            case (2)  ! components : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%components, ok2)
            case (3)  ! interleaved : bool
                call xc_take_bool(bytes, p, hi, wt, msg%interleaved, ok2)
            case (4)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (5)  ! units : string
                call xc_take_str(bytes, p, hi, wt, msg%units, ok2)
            case (6)  ! comment : string
                call xc_take_str(bytes, p, hi, wt, msg%comment, ok2)
            case (9)  ! offset : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%offset, ok2)
            case (10)  ! values : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%values, ok2)
            case (11)  ! size_hint : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%size_hint, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine vector64_parse


    subroutine vector64_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Vector64), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call vector64_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine vector64_save

    subroutine vector64_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Vector64), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call vector64_clear(msg)
        if (buf%n > 0) then
            call vector64_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine vector64_load

! ---- SparseMatrix (field numbers per vector.proto) ----

    subroutine sparsematrix_clear(msg)
        type(SparseMatrix), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%size_hint)) deallocate(msg%size_hint)
        if (allocated(msg%indices)) deallocate(msg%indices)
        if (allocated(msg%values)) deallocate(msg%values)
        call extrema_clear(msg%bounds)
    end subroutine sparsematrix_clear


    logical pure function sparsematrix_is_empty(msg) result(empty)
        type(SparseMatrix), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%size_hint)) then
            if (size(msg%size_hint) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%indices)) then
            if (size(msg%indices) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%values)) then
            if (size(msg%values) > 0) then
                empty = .false.
                return
            end if
        end if
        if (.not. extrema_is_empty(msg%bounds)) then
            empty = .false.
            return
        end if
    end function sparsematrix_is_empty


    subroutine sparsematrix_append(arr, elem)
        type(SparseMatrix), allocatable, intent(inout) :: arr(:)
        type(SparseMatrix), intent(in) :: elem
        type(SparseMatrix), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine sparsematrix_append


    subroutine sparsematrix_encode(msg, buf)
        type(SparseMatrix), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_str_field(buf, 1, msg%name)
        if (allocated(msg%size_hint)) call xc_put_packed_u32_field(buf, 2, msg%size_hint)
        if (allocated(msg%indices)) call xc_put_packed_u32_field(buf, 3, msg%indices)
        if (allocated(msg%values)) call xc_put_packed_f64_field(buf, 4, msg%values)
        if (.not. extrema_is_empty(msg%bounds)) then
            call xc_buf_reset(sb)
            call extrema_encode(msg%bounds, sb)
            call xc_put_msg_field(buf, 5, sb)
        end if
    end subroutine sparsematrix_encode


    subroutine sparsematrix_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(SparseMatrix), intent(inout) :: msg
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
            case (2)  ! size_hint : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%size_hint, ok2)
            case (3)  ! indices : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%indices, ok2)
            case (4)  ! values : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%values, ok2)
            case (5)  ! bounds : Extrema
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
    end subroutine sparsematrix_parse


    subroutine sparsematrix_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(SparseMatrix), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call sparsematrix_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine sparsematrix_save

    subroutine sparsematrix_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(SparseMatrix), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call sparsematrix_clear(msg)
        if (buf%n > 0) then
            call sparsematrix_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine sparsematrix_load

! ---- Rule (field numbers per vector.proto) ----

    subroutine rule_clear(msg)
        type(Rule), intent(inout) :: msg
        if (allocated(msg%pk)) deallocate(msg%pk)
        msg%op = 0
        msg%value = 0.0_real64
        if (allocated(msg%algorithms)) deallocate(msg%algorithms)
        if (allocated(msg%failed_nodes)) deallocate(msg%failed_nodes)
        if (allocated(msg%failed_values)) deallocate(msg%failed_values)
    end subroutine rule_clear


    logical pure function rule_is_empty(msg) result(empty)
        type(Rule), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%pk) > 0) then
            empty = .false.
            return
        end if
        if (msg%op /= 0) then
            empty = .false.
            return
        end if
        if (msg%value /= 0.0_real64) then
            empty = .false.
            return
        end if
        if (allocated(msg%algorithms)) then
            if (size(msg%algorithms) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%failed_nodes)) then
            if (size(msg%failed_nodes) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%failed_values)) then
            if (size(msg%failed_values) > 0) then
                empty = .false.
                return
            end if
        end if
    end function rule_is_empty


    subroutine rule_append(arr, elem)
        type(Rule), allocatable, intent(inout) :: arr(:)
        type(Rule), intent(in) :: elem
        type(Rule), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine rule_append


    subroutine rule_encode(msg, buf)
        type(Rule), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        integer :: i
        integer :: n_algorithms
        n_algorithms = 0
        if (allocated(msg%algorithms)) n_algorithms = size(msg%algorithms)
        call xc_put_str_field(buf, 1, msg%pk)
        call xc_put_u32_field(buf, 2, msg%op)
        call xc_put_f64_field(buf, 3, msg%value)
        do i = 1, n_algorithms
            call xc_put_str_elem(buf, 4, msg%algorithms(i))
        end do
        if (allocated(msg%failed_nodes)) call xc_put_packed_u32_field(buf, 5, msg%failed_nodes)
        if (allocated(msg%failed_values)) call xc_put_packed_f64_field(buf, 6, msg%failed_values)
    end subroutine rule_encode


    subroutine rule_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Rule), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! pk : string
                call xc_take_str(bytes, p, hi, wt, msg%pk, ok2)
            case (2)  ! op : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%op, ok2)
            case (3)  ! value : double
                call xc_take_f64(bytes, p, hi, wt, msg%value, ok2)
            case (4)  ! algorithms : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%algorithms, tmp)
                end block
            case (5)  ! failed_nodes : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%failed_nodes, ok2)
            case (6)  ! failed_values : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%failed_values, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine rule_parse


    subroutine rule_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Rule), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call rule_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine rule_save

    subroutine rule_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Rule), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call rule_clear(msg)
        if (buf%n > 0) then
            call rule_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine rule_load

! ---- Record64 (field numbers per vector.proto) ----

    subroutine record64_clear(msg)
        type(Record64), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        if (allocated(msg%owner)) deallocate(msg%owner)
        call revision_clear(msg%revision)
        msg%length_units = 0
        if (allocated(msg%requirements)) deallocate(msg%requirements)
        if (allocated(msg%data)) deallocate(msg%data)
        if (allocated(msg%matrix)) deallocate(msg%matrix)
    end subroutine record64_clear


    logical pure function record64_is_empty(msg) result(empty)
        type(Record64), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (xc_str_len(msg%owner) > 0) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (msg%length_units /= 0) then
            empty = .false.
            return
        end if
        if (allocated(msg%requirements)) then
            empty = .false.
            return
        end if
        if (allocated(msg%data)) then
            empty = .false.
            return
        end if
        if (allocated(msg%matrix)) then
            empty = .false.
            return
        end if
    end function record64_is_empty


    subroutine record64_append(arr, elem)
        type(Record64), allocatable, intent(inout) :: arr(:)
        type(Record64), intent(in) :: elem
        type(Record64), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine record64_append


    subroutine record64_encode(msg, buf)
        type(Record64), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb
        integer :: i
        integer :: n_requirements
        integer :: n_data
        integer :: n_matrix
        n_requirements = 0
        if (allocated(msg%requirements)) n_requirements = size(msg%requirements)
        n_data = 0
        if (allocated(msg%data)) n_data = size(msg%data)
        n_matrix = 0
        if (allocated(msg%matrix)) n_matrix = size(msg%matrix)
        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_str_field(buf, 2, msg%owner)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 3, sb)
        end if
        call xc_put_u32_field(buf, 8, msg%length_units)
        if (allocated(msg%requirements)) then
            do i = 1, n_requirements
                call xc_buf_reset(sb)
                call rule_encode(msg%requirements(i), sb)
                call xc_put_msg_field(buf, 9, sb)
            end do
        end if
        if (allocated(msg%data)) then
            do i = 1, n_data
                call xc_buf_reset(sb)
                call vector64_encode(msg%data(i), sb)
                call xc_put_msg_field(buf, 10, sb)
            end do
        end if
        if (allocated(msg%matrix)) then
            do i = 1, n_matrix
                call xc_buf_reset(sb)
                call sparsematrix_encode(msg%matrix(i), sb)
                call xc_put_msg_field(buf, 11, sb)
            end do
        end if
    end subroutine record64_encode


    subroutine record64_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Record64), intent(inout) :: msg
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
            case (2)  ! owner : string
                call xc_take_str(bytes, p, hi, wt, msg%owner, ok2)
            case (3)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (8)  ! length_units : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%length_units, ok2)
            case (9)  ! requirements : repeated Rule
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(Rule) :: elem
                        logical :: oko
                        call rule_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call rule_append(msg%requirements, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if
            case (10)  ! data : repeated Vector64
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
            case (11)  ! matrix : repeated SparseMatrix
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type(SparseMatrix) :: elem
                        logical :: oko
                        call sparsematrix_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call sparsematrix_append(msg%matrix, elem)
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
    end subroutine record64_parse


    subroutine record64_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Record64), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call record64_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine record64_save

    subroutine record64_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Record64), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call record64_clear(msg)
        if (buf%n > 0) then
            call record64_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine record64_load

! ---- UIndices (field numbers per vector.proto) ----

    subroutine uindices_clear(msg)
        type(UIndices), intent(inout) :: msg
        if (allocated(msg%name)) deallocate(msg%name)
        msg%components = 0
        msg%interleaved = .false.
        call revision_clear(msg%revision)
        msg%offset = 0_int64
        if (allocated(msg%values)) deallocate(msg%values)
    end subroutine uindices_clear


    logical pure function uindices_is_empty(msg) result(empty)
        type(UIndices), intent(in) :: msg
        empty = .true.
        if (xc_str_len(msg%name) > 0) then
            empty = .false.
            return
        end if
        if (msg%components /= 0) then
            empty = .false.
            return
        end if
        if (msg%interleaved) then
            empty = .false.
            return
        end if
        if (.not. revision_is_empty(msg%revision)) then
            empty = .false.
            return
        end if
        if (msg%offset /= 0_int64) then
            empty = .false.
            return
        end if
        if (allocated(msg%values)) then
            if (size(msg%values) > 0) then
                empty = .false.
                return
            end if
        end if
    end function uindices_is_empty


    subroutine uindices_append(arr, elem)
        type(UIndices), allocatable, intent(inout) :: arr(:)
        type(UIndices), intent(in) :: elem
        type(UIndices), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine uindices_append


    subroutine uindices_encode(msg, buf)
        type(UIndices), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
        type(xc_buf) :: sb

        call xc_put_str_field(buf, 1, msg%name)
        call xc_put_u32_field(buf, 2, msg%components)
        call xc_put_bool_field(buf, 3, msg%interleaved)
        if (.not. revision_is_empty(msg%revision)) then
            call xc_buf_reset(sb)
            call revision_encode(msg%revision, sb)
            call xc_put_msg_field(buf, 4, sb)
        end if
        call xc_put_u64_field(buf, 9, msg%offset)
        if (allocated(msg%values)) call xc_put_packed_u32_field(buf, 10, msg%values)
    end subroutine uindices_encode


    subroutine uindices_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(UIndices), intent(inout) :: msg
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
            case (2)  ! components : uint32
                call xc_take_u32(bytes, p, hi, wt, msg%components, ok2)
            case (3)  ! interleaved : bool
                call xc_take_bool(bytes, p, hi, wt, msg%interleaved, ok2)
            case (4)  ! revision : Revision
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call revision_parse(bytes, tlo, thi, msg%revision, ok2)
            case (9)  ! offset : uint64
                call xc_take_u64(bytes, p, hi, wt, msg%offset, ok2)
            case (10)  ! values : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%values, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine uindices_parse


    subroutine uindices_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(UIndices), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call uindices_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine uindices_save

    subroutine uindices_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(UIndices), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call uindices_clear(msg)
        if (buf%n > 0) then
            call uindices_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine uindices_load

! ---- Elements (field numbers per vector.proto) ----

    subroutine elements_clear(msg)
        type(Elements), intent(inout) :: msg
        if (allocated(msg%element_indices)) deallocate(msg%element_indices)
        if (allocated(msg%element_types)) deallocate(msg%element_types)
        if (allocated(msg%element_ids)) deallocate(msg%element_ids)
        if (allocated(msg%node_indices)) deallocate(msg%node_indices)
        if (allocated(msg%element_centers)) deallocate(msg%element_centers)
        if (allocated(msg%element_measures)) deallocate(msg%element_measures)
    end subroutine elements_clear


    logical pure function elements_is_empty(msg) result(empty)
        type(Elements), intent(in) :: msg
        empty = .true.
        if (allocated(msg%element_indices)) then
            if (size(msg%element_indices) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%element_types)) then
            if (size(msg%element_types) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%element_ids)) then
            if (size(msg%element_ids) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%node_indices)) then
            if (size(msg%node_indices) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%element_centers)) then
            if (size(msg%element_centers) > 0) then
                empty = .false.
                return
            end if
        end if
        if (allocated(msg%element_measures)) then
            if (size(msg%element_measures) > 0) then
                empty = .false.
                return
            end if
        end if
    end function elements_is_empty


    subroutine elements_append(arr, elem)
        type(Elements), allocatable, intent(inout) :: arr(:)
        type(Elements), intent(in) :: elem
        type(Elements), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine elements_append


    subroutine elements_encode(msg, buf)
        type(Elements), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf


        if (allocated(msg%element_indices)) call xc_put_packed_u32_field(buf, 1, msg%element_indices)
        if (allocated(msg%element_types)) call xc_put_packed_u32_field(buf, 2, msg%element_types)
        if (allocated(msg%element_ids)) call xc_put_packed_i32_field(buf, 3, msg%element_ids)
        if (allocated(msg%node_indices)) call xc_put_packed_u32_field(buf, 4, msg%node_indices)
        if (allocated(msg%element_centers)) call xc_put_packed_f64_field(buf, 10, msg%element_centers)
        if (allocated(msg%element_measures)) call xc_put_packed_f64_field(buf, 11, msg%element_measures)
    end subroutine elements_encode


    subroutine elements_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type(Elements), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
            case (1)  ! element_indices : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%element_indices, ok2)
            case (2)  ! element_types : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%element_types, ok2)
            case (3)  ! element_ids : int32
                call xc_take_packed_i32(bytes, p, hi, wt, msg%element_ids, ok2)
            case (4)  ! node_indices : uint32
                call xc_take_packed_u32(bytes, p, hi, wt, msg%node_indices, ok2)
            case (10)  ! element_centers : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%element_centers, ok2)
            case (11)  ! element_measures : double
                call xc_take_packed_f64(bytes, p, hi, wt, msg%element_measures, ok2)
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine elements_parse


    subroutine elements_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Elements), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call elements_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine elements_save

    subroutine elements_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type(Elements), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call elements_clear(msg)
        if (buf%n > 0) then
            call elements_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine elements_load

end module xc_vector