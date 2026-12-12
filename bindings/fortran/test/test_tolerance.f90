! Tolerance checks: the decoder must accept (a) unpacked repeated numerics
! (proto2-style or legacy writers) and (b) unknown fields from future schemas.
program test_tolerance
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    use xc_messages
    implicit none
    integer :: failures = 0

    call test_unpacked_repeated()
    call test_unknown_field()

    if (failures == 0) then
        print *, "test_tolerance: ALL PASS"
    else
        print *, "test_tolerance: ", failures, "FAILURES"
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

    ! craft a Vector64 stream whose packed fields arrive UNPACKED
    subroutine test_unpacked_repeated()
        type(xc_buf) :: buf
        type(Vector64) :: msg
        logical :: ok
        integer(int8), allocatable :: bytes(:)
        real(real64) :: d

        call xc_buf_reset(buf)
        ! field 1: name = "Unpacked"
        block
            character(len=:), allocatable :: s
            s = "Unpacked"
            call xc_put_str_field(buf, 1, s)
        end block
        ! fields 10 (values): three UNPACKED doubles (wire type F64 per element)
        d = 1.5_real64;  call xc_put_tag(buf, 10, WT_F64); call xc_put_f64_le(buf, d)
        d = -2.25_real64; call xc_put_tag(buf, 10, WT_F64); call xc_put_f64_le(buf, d)
        d = 3.0_real64;  call xc_put_tag(buf, 10, WT_F64); call xc_put_f64_le(buf, d)
        ! field 11 (size_hint): two UNPACKED uint32s (wire type VARINT per element)
        call xc_put_tag(buf, 11, WT_VARINT)
        call xc_put_varint(buf, 7_int64)
        call xc_put_tag(buf, 11, WT_VARINT)
        call xc_put_varint(buf, 8_int64)

        bytes = buf%b(1:buf%n)
        call vector64_clear(msg)
        call vector64_parse(bytes, 1, size(bytes) + 1, msg, ok)
        call check("unpacked: parse ok", ok)
        call check("unpacked: name", allocated(msg%name) .and. msg%name == "Unpacked")
        call check("unpacked: values merged", allocated(msg%values) .and. size(msg%values) == 3 .and. &
            abs(msg%values(1) - 1.5_real64) < 1.0e-15_real64 .and. &
            abs(msg%values(2) + 2.25_real64) < 1.0e-15_real64 .and. &
            abs(msg%values(3) - 3.0_real64) < 1.0e-15_real64)
        call check("unpacked: size_hint merged", allocated(msg%size_hint) .and. size(msg%size_hint) == 2 .and. &
            msg%size_hint(1) == 7_int32 .and. msg%size_hint(2) == 8_int32)
    end subroutine test_unpacked_repeated

    ! craft a stream with an unknown future field (99, LD) between known fields
    subroutine test_unknown_field()
        type(xc_buf) :: buf
        type(Vector64) :: msg
        logical :: ok
        integer(int8), allocatable :: bytes(:)

        call xc_buf_reset(buf)
        block
            character(len=:), allocatable :: s
            s = "Forward"
            call xc_put_str_field(buf, 1, s)
        end block
        call xc_put_u32_field(buf, 2, 42)
        block
            character(len=:), allocatable :: future
            future = "schema of the future"
            call xc_put_str_field(buf, 99, future)      ! unknown field: must be skipped
        end block
        block
            character(len=:), allocatable :: s2
            s2 = "tail"
            call xc_put_str_field(buf, 5, s2)           ! units after the unknown field
        end block

        bytes = buf%b(1:buf%n)
        call vector64_clear(msg)
        call vector64_parse(bytes, 1, size(bytes) + 1, msg, ok)
        call check("unknown: parse ok", ok)
        call check("unknown: name intact", allocated(msg%name) .and. msg%name == "Forward")
        call check("unknown: components intact", msg%components == 42)
        call check("unknown: units after skip", allocated(msg%units) .and. msg%units == "tail")
    end subroutine test_unknown_field

end program test_tolerance
