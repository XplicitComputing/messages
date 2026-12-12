! Unit tests for the xc_wire codec, checked against known protobuf wire vectors.
program test_wire
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_wire
    implicit none
    integer :: failures = 0

    call test_varint_known()
    call test_varint_roundtrip()
    call test_tags()
    call test_ld_and_strings()
    call test_fixed_words()
    call test_packed_arrays()
    call test_skip_unknown()
    call test_file_io()

    if (failures == 0) then
        print *, "test_wire: ALL PASS"
    else
        print *, "test_wire: ", failures, "FAILURES"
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

    ! unsigned interpretation of stored bytes (0..255), for readable expectations
    function ubv(b) result(v)
        integer(int8), intent(in) :: b(:)
        integer(int32) :: v(size(b))
        v = int(b, 4) + merge(256, 0, b < 0_int8)
    end function ubv

    ! known vectors from the protobuf encoding spec
    subroutine test_varint_known()
        type(xc_buf) :: buf
        integer(int32) :: expect(12)
        call xc_buf_reset(buf)
        call xc_put_varint(buf, 0_int64)                       ! 00
        call xc_put_varint(buf, 1_int64)                       ! 01
        call xc_put_varint(buf, 127_int64)                     ! 7F
        call xc_put_varint(buf, 128_int64)                     ! 80 01
        call xc_put_varint(buf, 300_int64)                     ! AC 02  (spec example)
        call xc_put_varint(buf, 2_int64**32 - 1)               ! uint32 max: FF FF FF FF 0F
        expect = [0, 1, 127, 128, 1, 172, 2, 255, 255, 255, 255, 15]
        call check("varint known bytes", buf%n == 12 .and. all(ubv(buf%b(1:buf%n)) == expect))
    end subroutine test_varint_known

    subroutine test_varint_roundtrip()
        type(xc_buf) :: buf
        integer(int8), allocatable :: bytes(:)
        integer(int64) :: vals(7), v
        integer :: p, hi, i
        logical :: ok
        vals = [0_int64, 1_int64, 127_int64, 128_int64, &
                16383_int64, 2_int64**32, huge(0_int64)]       ! huge = 2^63-1 (max positive)
        do i = 1, size(vals)
            call xc_buf_reset(buf)
            call xc_put_varint(buf, vals(i))
            bytes = buf%b(1:buf%n)
            p = 1; hi = size(bytes) + 1
            call xc_get_varint(bytes, p, hi, v, ok)
            call check("varint roundtrip", ok .and. v == vals(i))
        end do
        ! -1 must occupy exactly 10 bytes (sign extension to 64 bits)
        call xc_buf_reset(buf)
        call xc_put_varint(buf, -1_int64)
        call check("varint(-1) is 10 bytes", buf%n == 10)
        ! and roundtrips bit-exactly
        bytes = buf%b(1:buf%n)
        p = 1; hi = size(bytes) + 1
        call xc_get_varint(bytes, p, hi, v, ok)
        call check("varint(-1) roundtrip", ok .and. v == -1_int64)
    end subroutine test_varint_roundtrip

    subroutine test_tags()
        type(xc_buf) :: buf
        integer(int8), allocatable :: bytes(:)
        integer :: p, hi, fnum, wt
        logical :: ok
        call xc_buf_reset(buf)
        call xc_put_tag(buf, 1, WT_LD)                         ! field 1, LD -> single byte 0x0A
        call xc_put_tag(buf, 41, WT_VARINT)                    ! field 41 (Meta.length_units), varint
        bytes = buf%b(1:buf%n)
        call check("tag(1,LD) == 0x0A", all(ubv(buf%b(1:1)) == 10))
        p = 1; hi = size(bytes) + 1
        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("tag roundtrip 1", ok .and. fnum == 1 .and. wt == WT_LD)
        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("tag roundtrip 41", ok .and. fnum == 41 .and. wt == WT_VARINT)
    end subroutine test_tags

    subroutine test_ld_and_strings()
        type(xc_buf) :: buf
        integer(int8), allocatable :: bytes(:)
        character(len=:), allocatable :: s
        integer :: p, hi, fnum, wt
        logical :: ok
        call xc_buf_reset(buf)
        block
            character(len=:), allocatable :: pos
            pos = "Position"
            call xc_put_str_field(buf, 1, pos)
        end block
        block
            character(len=:), allocatable :: empty             ! unallocated == empty string
            call xc_put_str_field(buf, 5, empty)               ! default omitted -> no bytes
        end block
        bytes = buf%b(1:buf%n)
        p = 1; hi = size(bytes) + 1
        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("str field num", ok .and. fnum == 1 .and. wt == WT_LD)
        call xc_take_str(bytes, p, hi, wt, s, ok)
        call check("string roundtrip", ok .and. allocated(s) .and. s == "Position")
        call xc_get_tag(bytes, p, hi, fnum, wt, ok)            ! should hit end -> not ok
        call check("no trailing fields (empty string omitted)", .not. ok)
    end subroutine test_ld_and_strings

    subroutine test_fixed_words()
        type(xc_buf) :: buf
        integer(int32) :: expect(9)
        ! tag(field=1, WT_F64) = (1<<3)|1 = 0x09; double 1.0 LE: 00..F0 3F
        call xc_buf_reset(buf)
        call xc_put_f64_field(buf, 1, 1.0_real64)
        expect = [9, 0, 0, 0, 0, 0, 0, 240, 63]
        call check("f64 field LE bytes", buf%n == 9 .and. all(ubv(buf%b(1:9)) == expect))
        ! tag(field=1, WT_F32) = (1<<3)|5 = 0x0D; float 1.0 LE: 00 00 80 3F
        call xc_buf_reset(buf)
        call xc_put_f32_field(buf, 1, 1.0_real32)
        expect = [13, 0, 0, 128, 63, 0, 0, 0, 0]
        call check("f32 field LE bytes", buf%n == 5 .and. all(ubv(buf%b(1:5)) == expect(1:5)))
    end subroutine test_fixed_words

    subroutine test_packed_arrays()
        type(xc_buf) :: buf
        integer(int8), allocatable :: bytes(:)
        real(real64), allocatable :: vals(:), back(:)
        integer(int32), allocatable :: idx(:), iback(:)
        logical, allocatable :: flags(:), fback(:)
        integer :: p, hi, fnum, wt
        logical :: ok

        allocate(real(real64) :: vals(3)); vals = [1.5_real64, -2.25_real64, 0.0_real64]
        allocate(integer(int32) :: idx(4))
        idx = [0_int32, 1_int32, -1_int32, -1_int32]           ! last: uint32 max as int32 bits
        allocate(logical :: flags(3)); flags = [.true., .false., .true.]

        call xc_buf_reset(buf)
        call xc_put_packed_f64_field(buf, 10, vals)
        call xc_put_packed_u32_field(buf, 11, idx)
        call xc_put_packed_bool_field(buf, 7, flags)
        bytes = buf%b(1:buf%n)

        p = 1; hi = size(bytes) + 1
        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("packed f64 tag", ok .and. fnum == 10 .and. wt == WT_LD)
        call xc_take_packed_f64(bytes, p, hi, wt, back, ok)
        call check("packed f64 roundtrip", ok .and. size(back) == 3 .and. &
            all(abs(back - vals) < 1.0e-15_real64))

        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("packed u32 tag", ok .and. fnum == 11)
        call xc_take_packed_u32(bytes, p, hi, wt, iback, ok)
        call check("packed u32 roundtrip (incl. uint32-max bit pattern)", ok .and. size(iback) == 4 .and. &
            iback(1) == 0_int32 .and. iback(2) == 1_int32 .and. iback(3) == -1_int32 .and. &
            iback(4) == -1_int32)

        call xc_get_tag(bytes, p, hi, fnum, wt, ok)
        call check("packed bool tag", ok .and. fnum == 7)
        call xc_take_packed_bool(bytes, p, hi, wt, fback, ok)
        call check("packed bool roundtrip", ok .and. size(fback) == 3 .and. all(fback .eqv. flags))
    end subroutine test_packed_arrays

    subroutine test_skip_unknown()
        ! craft: known field 1 (varint 42), unknown field 99 (LD "skipme"), known field 1 again
        type(xc_buf) :: buf
        integer(int8), allocatable :: bytes(:)
        integer :: p, hi, fnum, wt
        integer(int64) :: v_i64
        logical :: ok
        call xc_buf_reset(buf)
        call xc_put_i64_field(buf, 1, 42_int64)
        block
            character(len=:), allocatable :: junk
            junk = "skipme"
            call xc_put_str_field(buf, 99, junk)               ! unknown field: must be skippable
        end block
        call xc_put_i64_field(buf, 1, 43_int64)                ! repeated occurrence: merge semantics
        bytes = buf%b(1:buf%n)
        p = 1; hi = size(bytes) + 1
        v_i64 = 0
        call xc_get_tag(bytes, p, hi, fnum, wt, ok); call check("skip: tag1", ok .and. fnum == 1)
        call xc_take_i64(bytes, p, hi, wt, v_i64, ok);      call check("skip: val 42", ok .and. v_i64 == 42)
        call xc_get_tag(bytes, p, hi, fnum, wt, ok);      call check("skip: tag99", ok .and. fnum == 99)
        call xc_skip_field(bytes, p, hi, wt, ok);         call check("skip: consumed", ok)
        call xc_get_tag(bytes, p, hi, fnum, wt, ok);      call check("skip: tag1 again", ok .and. fnum == 1)
        call xc_take_i64(bytes, p, hi, wt, v_i64, ok);   call check("skip: val 43", ok .and. v_i64 == 43)
    end subroutine test_skip_unknown

    subroutine test_file_io()
        type(xc_buf) :: buf, loaded
        integer :: ierr
        call xc_buf_reset(buf)
        block
            character(len=:), allocatable :: payload
            payload = "file roundtrip"
            call xc_put_str_field(buf, 1, payload)
        end block
        call xc_write_file("test_wire.bin", buf, ierr)
        call check("write file", ierr == 0)
        call xc_read_file("test_wire.bin", loaded, ierr)
        call check("read file", ierr == 0 .and. loaded%n == buf%n .and. &
            all(loaded%b(1:loaded%n) == buf%b(1:buf%n)))
    end subroutine test_file_io

end program test_wire
