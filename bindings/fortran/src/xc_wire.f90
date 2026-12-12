!----------------------------------------------------------------------------!--
!  xc_wire -- foundation of the XC-Messages file & wire codec                   !
!                                                                               !
!  A protobuf-3 message is a conserved flux of tagged fields through bytes:     !
!      tag = (field_number << 3) | wire_type                                    !
!  with values carried as varints, fixed64/fixed32 words, or length-delimited   !
!  blobs (strings, embedded messages, packed repeated scalars).                 !
!                                                                               !
!  This module implements those primitives; the message modules (xc_vector,     !
!  xc_spatial, xc_meta, xc_concept) layer typed accessors on top.  Encoding is  !
!  byte-exact with protoc-generated bindings; decoding tolerates field order,   !
!  packed/unpacked variants, and unknown fields (forward compatibility).        !
!                                                                               !
!  Window convention: every bound 'hi' is EXCLUSIVE (one past the last valid    !
!  index); length-delimited payloads are returned as half-open [lo, hi).        !
!                                                                               !
!  SPDX-License-Identifier: BSD-3-Clause                                        !
!----------------------------------------------------------------------------!--
module xc_wire
    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64
    implicit none
    private

    ! ---- wire types: the four carriers of the protobuf flux ----
    integer(int32), parameter, public :: WT_VARINT = 0   ! uint32/int32/bool/enum/uint64/int64
    integer(int32), parameter, public :: WT_F64    = 1   ! double: fixed 64-bit word
    integer(int32), parameter, public :: WT_LD     = 2   ! string/bytes/embedded/packed repeated
    integer(int32), parameter, public :: WT_F32    = 5   ! float: fixed 32-bit word

    ! ---- growable byte image: the file & wire buffer ----
    type, public :: xc_buf
        integer(int8), allocatable :: b(:)     ! byte storage (signed int8; bits preserved)
        integer :: n = 0                       ! valid bytes occupy b(1:n)
    end type xc_buf

    ! ---- repeated-string element wrapper ----
    ! gfortran (and some other compilers) mis-handle assignment to elements of
    ! allocatable deferred-length character arrays (truncate/pad instead of
    ! reallocating). Wrapping each string in a derived type routes every
    ! assignment through the rock-solid scalar deferred-character path.
    type, public :: xc_str
        character(len=:), allocatable :: s
    end type xc_str

    public :: xc_buf_reset                     ! rewind to empty, keep capacity
    public :: xc_write_file, xc_read_file      ! file I/O for byte images
    public :: xc_str_len                       ! safe length of deferred-length string

    ! ---- raw primitives (cursor-based) ----
    public :: xc_put_varint, xc_get_varint
    public :: xc_put_f64_le, xc_put_f32_le             ! raw fixed-width word writers
    public :: xc_put_tag,    xc_get_tag
    public :: xc_put_ld,     xc_get_ld
    public :: xc_skip_field

    ! ---- field-level encoders (proto3 semantics: default values omitted) ----
    public :: xc_put_i64_field,  xc_put_u64_field
    public :: xc_put_i32_field,  xc_put_u32_field
    public :: xc_put_bool_field
    public :: xc_put_f64_field,  xc_put_f32_field
    public :: xc_put_str_field,  xc_put_msg_field
    public :: xc_put_packed_i32_field, xc_put_packed_u32_field
    public :: xc_put_packed_i64_field, xc_put_packed_u64_field
    public :: xc_put_packed_bool_field
    public :: xc_put_packed_f64_field, xc_put_packed_f32_field

    ! ---- field-level decoders (tolerant: mismatched wire types are skipped) ----
    public :: xc_take_i64,  xc_take_u64,  xc_take_i32,  xc_take_u32
    public :: xc_take_bool
    public :: xc_take_f64,  xc_take_f32
    public :: xc_take_str
    public :: xc_take_msg                       ! yields sub-message window for recursion
    public :: xc_take_packed_i32, xc_take_packed_u32
    public :: xc_take_packed_i64, xc_take_packed_u64
    public :: xc_take_packed_bool
    public :: xc_take_packed_f64, xc_take_packed_f32
    public :: xc_str_append                   ! append one string to a repeated-string array
    public :: xc_put_str_elem                 ! emit one repeated-string element (even if empty)

    ! ---- endianness probe state (lazily initialized) ----
    logical :: probed = .false.
    logical :: host_le = .true.

contains

    ! ========================================================================
    !  buffer management
    ! ========================================================================

    subroutine xc_buf_reset(buf)
        type(xc_buf), intent(inout) :: buf
        buf%n = 0
    end subroutine xc_buf_reset

    subroutine buf_reserve(buf, extra)
        type(xc_buf), intent(inout) :: buf
        integer, intent(in) :: extra
        integer(int8), allocatable :: grown(:)
        integer :: cap, need
        need = buf%n + extra
        ! NOTE: never call size() directly on an unallocated allocatable component;
        ! some compilers misreport its size (gfortran returns 1). Guard explicitly.
        cap = 0
        if (allocated(buf%b)) cap = size(buf%b)
        if (need <= cap) return
        if (cap == 0) cap = 256
        do while (cap < need)
            cap = 2 * cap                                   ! geometric growth: amortized O(1)
        end do
        allocate(grown(cap))
        if (buf%n > 0) grown(1:buf%n) = buf%b(1:buf%n)
        call move_alloc(grown, buf%b)
    end subroutine buf_reserve

    subroutine buf_push(buf, byte)
        type(xc_buf), intent(inout) :: buf
        integer(int8), intent(in) :: byte
        call buf_reserve(buf, 1)
        buf%n = buf%n + 1
        buf%b(buf%n) = byte
    end subroutine buf_push

    subroutine buf_append(buf, src)
        type(xc_buf), intent(inout) :: buf
        integer(int8), intent(in) :: src(:)
        if (size(src) == 0) return
        call buf_reserve(buf, size(src))
        buf%n = buf%n + size(src)
        buf%b(buf%n - size(src) + 1:) = src
    end subroutine buf_append

    ! byte value helpers: signed int8 storage <-> unsigned 0..255 interpretation
    integer(int32) pure function byte_val(b) result(v)
        integer(int8), intent(in) :: b
        v = int(b, 4) + merge(256, 0, b < 0_int8)             ! negative bits -> +256 (unsigned)
    end function byte_val

    integer(int8) pure function byte_of(v) result(s)
        integer(int32), intent(in) :: v                        ! 0..255
        s = merge(int(v - 256, 1), int(v, 1), v >= 128)
    end function byte_of

    ! safe length of a deferred-length string (unallocated <=> empty)
    integer pure function xc_str_len(s) result(n)
        character(len=:), allocatable, intent(in) :: s
        n = 0
        if (allocated(s)) n = len(s)
    end function xc_str_len

    ! floor modulo into [0, m): Fortran MOD truncates toward zero, so correct sign
    integer(int64) pure function floor_mod(x, m) result(r)
        integer(int64), intent(in) :: x
        integer(int64), intent(in) :: m                        ! m > 0
        r = mod(x, m)
        if (r < 0_int64) r = r + m
    end function floor_mod

    subroutine probe_endian()
        ! fixed-width words travel little-endian on the wire; transfer() is
        ! host-native, so reverse bytes only on big-endian hosts (probed lazily)
        integer(int32) :: one
        integer(int8) :: pb(4)
        if (probed) return
        one = 1_int32
        pb = transfer(one, pb)
        host_le = (pb(1) == 1_int8)
        probed = .true.
    end subroutine probe_endian

    ! ========================================================================
    !  varint: base-128 flux, LSB-first groups of 7 bits, MSB continuation
    ! ========================================================================

    subroutine xc_put_varint(buf, val)
        type(xc_buf), intent(inout) :: buf
        integer(int64), intent(in) :: val                      ! bits interpreted as uint64
        integer(int64) :: u, seven
        u = val
        do while (.true.)
            seven = iand(u, 127_int64)                         ! low 7 bits (AND is sign-safe)
            u = ushr64(u, 7)                                   ! advance without sign pollution
            if (u == 0_int64) then
                call buf_push(buf, byte_of(int(seven, 4)))     ! final group: no continuation
                exit
            end if
            call buf_push(buf, byte_of(int(ior(seven, 128_int64), 4)))
        end do
    end subroutine xc_put_varint

    ! unsigned right shift for int64 via floor division (portable; avoids reliance
    ! on processor-dependent shift fill semantics)
    integer(int64) pure function ushr64(x, n) result(r)
        integer(int64), intent(in) :: x
        integer(int32), intent(in) :: n                        ! 0 <= n < 64
        integer(int64) :: d, q
        if (n == 0_int32) then
            r = x
            return
        end if
        d = (2_int64) ** n
        q = (x - floor_mod(x, d)) / d                          ! exact floor division
        if (x < 0_int64) q = q + (2_int64) ** (64 - n)         ! wrap for unsigned interpretation
        r = q
    end function ushr64

    integer(int32) pure function ushr32(x, n) result(r)
        integer(int32), intent(in) :: x
        integer(int32), intent(in) :: n                        ! 0 <= n < 32
        integer(int32) :: d, q
        if (n == 0) then
            r = x
            return
        end if
        d = 2 ** n
        q = (x - int(floor_mod(int(x, 8), int(d, 8)), 4)) / d  ! exact floor division
        if (x < 0) q = q + 2 ** (32 - n)
        r = q
    end function ushr32

    subroutine xc_get_varint(bytes, p, hi, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p                            ! cursor; advances past the varint
        integer, intent(in) :: hi                              ! exclusive bound: valid positions p < hi
        integer(int64), intent(out) :: val                     ! bits as uint64/int64
        logical, intent(out) :: ok
        integer(int32) :: rv, seven
        integer(int64) :: acc, mult
        integer :: k
        integer(int64), parameter :: I64_MIN = -(2_int64 ** 62) * 2   ! bit-63 pattern

        ok = .false.
        val = 0_int64
        acc = 0_int64
        mult = 1_int64
        do k = 1, 10                                           ! protobuf caps varints at 10 bytes
            if (p >= hi) return                                ! truncated flux
            rv = byte_val(bytes(p))
            p = p + 1
            seven = iand(rv, 127)
            if (k < 10) then
                acc = acc + int(seven, 8) * mult               ! mult <= 2^56: no overflow
                mult = mult * 128_int64
            else
                if (rv >= 128) return                          ! malformed: exceeds 10 bytes
                if (seven /= 0) acc = ior(acc, I64_MIN)        ! set bit 63
            end if
            if (rv < 128) then                                 ! continuation bit clear: done
                val = acc
                ok = .true.
                return
            end if
        end do
    end subroutine xc_get_varint

    ! ========================================================================
    !  tags: (field_number << 3) | wire_type, varint-encoded
    ! ========================================================================

    subroutine xc_put_tag(buf, fnum, wt)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int32), intent(in) :: wt
        call xc_put_varint(buf, int(fnum, 8) * 8_int64 + int(wt, 8))
    end subroutine xc_put_tag

    subroutine xc_get_tag(bytes, p, hi, fnum, wt, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(out) :: fnum
        integer(int32), intent(out) :: wt
        logical, intent(out) :: ok
        integer(int64) :: v, fn
        call xc_get_varint(bytes, p, hi, v, ok)
        if (.not. ok) return
        fn = ushr64(v, 3)
        if (fn > (2_int64 ** 29) - 1) then                     ! field numbers cap at 2^29 - 1
            ok = .false.
            return
        end if
        fnum = int(fn, 4)
        wt   = int(iand(v, 7_int64), 4)
        if (fnum < 1) ok = .false.                             ! field numbers start at 1
    end subroutine xc_get_tag

    ! ========================================================================
    !  length-delimited windows: varint byte-count followed by raw bytes
    ! ========================================================================

    subroutine xc_put_ld(buf, fnum, src)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int8), intent(in) :: src(:)
        call xc_put_tag(buf, fnum, WT_LD)
        call xc_put_varint(buf, int(size(src), 8))
        if (size(src) > 0) call buf_append(buf, src)
    end subroutine xc_put_ld

    subroutine xc_get_ld(bytes, p, hi, lo, out_hi, ok)
        ! yields half-open window [lo, out_hi) of the payload; empty <=> out_hi == lo
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer, intent(out) :: lo, out_hi
        logical, intent(out) :: ok
        integer(int64) :: len64
        call xc_get_varint(bytes, p, hi, len64, ok)
        if (.not. ok) return
        if (len64 < 0_int64 .or. len64 > int(hi - p, 8)) then
            ok = .false.                                       ! declared length exceeds window
            return
        end if
        lo = p
        out_hi = p + int(len64, 4)
        p = out_hi
        ok = .true.
    end subroutine xc_get_ld

    ! ========================================================================
    !  unknown-field skipping: keeps the cursor in sync for forward compat
    ! ========================================================================

    recursive subroutine xc_skip_field(bytes, p, hi, wt, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        logical, intent(out) :: ok
        integer :: depth, fn, inner_wt
        integer(int64) :: dummy
        ok = .true.
        select case (wt)
        case (WT_VARINT)
            call xc_get_varint(bytes, p, hi, dummy, ok)
        case (WT_F64)
            ok = (p + 8 <= hi)
            if (ok) p = p + 8
        case (WT_LD)
            call xc_get_ld(bytes, p, hi, fn, inner_wt, ok)     ! reuse: lo->fn, out_hi->inner_wt
        case (WT_F32)
            ok = (p + 4 <= hi)
            if (ok) p = p + 4
        case (3, 4)                                            ! legacy groups: scan to end-group
            depth = 1
            do while (depth > 0 .and. p < hi)
                call xc_get_tag(bytes, p, hi, fn, inner_wt, ok)
                if (.not. ok) return
                select case (inner_wt)
                case (3);     depth = depth + 1
                case (4);     depth = depth - 1
                case default; call xc_skip_field(bytes, p, hi, inner_wt, ok)
                end select
                if (.not. ok) return
            end do
            ok = (depth == 0)
        case default
            ok = .false.                                       ! reserved wire types 6,7
        end select
    end subroutine xc_skip_field

    ! ========================================================================
    !  fixed-width IEEE-754 words (little-endian on the wire)
    ! ========================================================================

    subroutine xc_put_f64_le(buf, x)
        type(xc_buf), intent(inout) :: buf
        real(real64), intent(in) :: x
        integer(int8) :: blk(8)
        call probe_endian()
        blk = transfer(x, blk)
        if (.not. host_le) blk = blk(8:1:-1)
        call buf_append(buf, blk)
    end subroutine xc_put_f64_le

    subroutine get_f64_at(bytes, p, hi, x, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: p, hi                           ! exclusive bound
        real(real64), intent(out) :: x
        logical, intent(out) :: ok
        integer(int8) :: blk(8)
        call probe_endian()
        ok = (p + 8 <= hi)
        if (.not. ok) return
        blk = bytes(p:p+7)
        if (.not. host_le) blk = blk(8:1:-1)
        x = transfer(blk, x)
    end subroutine get_f64_at

    subroutine xc_put_f32_le(buf, x)
        type(xc_buf), intent(inout) :: buf
        real(real32), intent(in) :: x
        integer(int8) :: blk(4)
        call probe_endian()
        blk = transfer(x, blk)
        if (.not. host_le) blk = blk(4:1:-1)
        call buf_append(buf, blk)
    end subroutine xc_put_f32_le

    subroutine get_f32_at(bytes, p, hi, x, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: p, hi                           ! exclusive bound
        real(real32), intent(out) :: x
        logical, intent(out) :: ok
        integer(int8) :: blk(4)
        call probe_endian()
        ok = (p + 4 <= hi)
        if (.not. ok) return
        blk = bytes(p:p+3)
        if (.not. host_le) blk = blk(4:1:-1)
        x = transfer(blk, x)
    end subroutine get_f32_at

    ! big-endian fallbacks: explicit little-endian byte packing of one word
    function pack_f64_le(x) result(blk)
        real(real64), intent(in) :: x
        integer(int8) :: blk(8)
        integer(int64) :: w
        integer :: k
        w = transfer(x, w)
        do k = 0, 7
            blk(k+1) = byte_of(int(iand(ushr64(w, 8*k), 255_int64), 4))
        end do
    end function pack_f64_le

    function pack_f32_le(x) result(blk)
        real(real32), intent(in) :: x
        integer(int8) :: blk(4)
        integer(int32) :: w
        integer :: k
        w = transfer(x, w)
        do k = 0, 3
            blk(k+1) = byte_of(int(iand(ushr32(w, 8*k), 255), 4))
        end do
    end function pack_f32_le

    ! ========================================================================
    !  field-level encoders (proto3: omit default values; pack repeated numerics)
    ! ========================================================================

    subroutine xc_put_i64_field(buf, fnum, val)                ! int64/uint64 share the varint path
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int64), intent(in) :: val
        if (val == 0_int64) return                             ! proto3 default omitted
        call xc_put_tag(buf, fnum, WT_VARINT)
        call xc_put_varint(buf, val)                           ! bit-exact flux
    end subroutine xc_put_i64_field

    subroutine xc_put_u64_field(buf, fnum, val)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int64), intent(in) :: val                      ! bits as uint64 (>= 2^63 wraps negative)
        if (val == 0_int64) return
        call xc_put_tag(buf, fnum, WT_VARINT)
        call xc_put_varint(buf, val)
    end subroutine xc_put_u64_field

    subroutine xc_put_i32_field(buf, fnum, val)                ! int32: sign-extend to 64 bits
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int32), intent(in) :: val
        if (val == 0) return
        call xc_put_tag(buf, fnum, WT_VARINT)
        call xc_put_varint(buf, int(val, 8))                   ! negative -> 10-byte varint
    end subroutine xc_put_i32_field

    subroutine xc_put_u32_field(buf, fnum, val)                ! uint32: zero-extend to 64 bits
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int32), intent(in) :: val                      ! stored as int32 bit pattern
        integer(int64) :: u
        if (val == 0) return
        u = int(val, 8)
        if (u < 0_int64) u = u + (2_int64 ** 32)               ! reinterpret bits as unsigned
        call xc_put_tag(buf, fnum, WT_VARINT)
        call xc_put_varint(buf, u)
    end subroutine xc_put_u32_field

    subroutine xc_put_bool_field(buf, fnum, val)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        logical, intent(in) :: val
        if (.not. val) return                                  ! proto3 default omitted
        call xc_put_tag(buf, fnum, WT_VARINT)
        call xc_put_varint(buf, 1_int64)
    end subroutine xc_put_bool_field

    subroutine xc_put_f64_field(buf, fnum, x)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        real(real64), intent(in) :: x
        if (x == 0.0_real64) return                            ! proto3 default omitted
        call xc_put_tag(buf, fnum, WT_F64)
        call xc_put_f64_le(buf, x)
    end subroutine xc_put_f64_field

    subroutine xc_put_f32_field(buf, fnum, x)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        real(real32), intent(in) :: x
        if (x == 0.0_real32) return
        call xc_put_tag(buf, fnum, WT_F32)
        call xc_put_f32_le(buf, x)
    end subroutine xc_put_f32_field

    subroutine xc_put_str_field(buf, fnum, s)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        character(len=:), allocatable, intent(in) :: s
        integer(int8), allocatable :: blk(:)
        if (.not. allocated(s)) return                         ! proto3 default omitted
        if (len(s) == 0) return
        blk = transfer(s, blk)                                 ! bits preserved verbatim
        call xc_put_ld(buf, fnum, blk)
    end subroutine xc_put_str_field

    subroutine xc_put_msg_field(buf, fnum, sb)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        type(xc_buf), intent(in) :: sb                         ! pre-encoded sub-message image
        if (sb%n == 0) then
            call xc_put_tag(buf, fnum, WT_LD)
            call xc_put_varint(buf, 0_int64)
        else
            call xc_put_ld(buf, fnum, sb%b(1:sb%n))
        end if
    end subroutine xc_put_msg_field

    ! ---- packed repeated encoders: one length-delimited blob of values ----

    subroutine xc_put_packed_i32_field(buf, fnum, arr)         ! int32 elements: sign-extended varints
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int32), intent(in) :: arr(:)
        type(xc_buf) :: blob
        integer :: i
        if (size(arr) == 0) return
        do i = 1, size(arr)
            call xc_put_varint(blob, int(arr(i), 8))
        end do
        call xc_put_ld(buf, fnum, blob%b(1:blob%n))
    end subroutine xc_put_packed_i32_field

    subroutine xc_put_packed_u32_field(buf, fnum, arr)         ! uint32 elements: zero-extended varints
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int32), intent(in) :: arr(:)
        type(xc_buf) :: blob
        integer :: i
        integer(int64) :: u
        if (size(arr) == 0) return
        do i = 1, size(arr)
            u = int(arr(i), 8)
            if (u < 0_int64) u = u + (2_int64 ** 32)
            call xc_put_varint(blob, u)
        end do
        call xc_put_ld(buf, fnum, blob%b(1:blob%n))
    end subroutine xc_put_packed_u32_field

    subroutine xc_put_packed_i64_field(buf, fnum, arr)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int64), intent(in) :: arr(:)
        type(xc_buf) :: blob
        integer :: i
        if (size(arr) == 0) return
        do i = 1, size(arr)
            call xc_put_varint(blob, arr(i))
        end do
        call xc_put_ld(buf, fnum, blob%b(1:blob%n))
    end subroutine xc_put_packed_i64_field

    subroutine xc_put_packed_u64_field(buf, fnum, arr)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        integer(int64), intent(in) :: arr(:)
        type(xc_buf) :: blob
        integer :: i
        if (size(arr) == 0) return
        do i = 1, size(arr)
            call xc_put_varint(blob, arr(i))                   ! bit-exact varint flux
        end do
        call xc_put_ld(buf, fnum, blob%b(1:blob%n))
    end subroutine xc_put_packed_u64_field

    subroutine xc_put_packed_bool_field(buf, fnum, arr)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        logical, intent(in) :: arr(:)
        integer(int8), allocatable :: blk(:)
        if (size(arr) == 0) return
        blk = merge(1_int8, 0_int8, arr)                       ! one byte per flag
        call xc_put_ld(buf, fnum, blk)
    end subroutine xc_put_packed_bool_field

    subroutine xc_put_packed_f64_field(buf, fnum, arr)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        real(real64), intent(in) :: arr(:)
        integer(int8), allocatable :: blk(:)
        integer :: m, i
        if (size(arr) == 0) return
        m = size(arr)
        allocate(blk(8 * m))
        call probe_endian()
        if (host_le) then
            blk = transfer(arr, blk)                           ! single contiguous copy: fast path
        else
            do i = 1, m
                blk(8*(i-1)+1 : 8*i) = pack_f64_le(arr(i))
            end do
        end if
        call xc_put_ld(buf, fnum, blk)
    end subroutine xc_put_packed_f64_field

    subroutine xc_put_packed_f32_field(buf, fnum, arr)
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        real(real32), intent(in) :: arr(:)
        integer(int8), allocatable :: blk(:)
        integer :: m, i
        if (size(arr) == 0) return
        m = size(arr)
        allocate(blk(4 * m))
        call probe_endian()
        if (host_le) then
            blk = transfer(arr, blk)
        else
            do i = 1, m
                blk(4*(i-1)+1 : 4*i) = pack_f32_le(arr(i))
            end do
        end if
        call xc_put_ld(buf, fnum, blk)
    end subroutine xc_put_packed_f32_field

    ! ========================================================================
    !  field-level decoders (tolerant of wire-type mismatch: skip and continue)
    ! ========================================================================

    subroutine xc_take_i64(bytes, p, hi, wt, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int64), intent(out) :: val
        logical, intent(out) :: ok
        val = 0_int64
        if (wt == WT_VARINT) then
            call xc_get_varint(bytes, p, hi, val, ok)
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_i64

    subroutine xc_take_u64(bytes, p, hi, wt, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int64), intent(out) :: val                     ! bits as uint64 (wraps if >= 2^63)
        logical, intent(out) :: ok
        call xc_take_i64(bytes, p, hi, wt, val, ok)            ! bit-identical path
    end subroutine xc_take_u64

    integer(int32) pure function truncate_i64_to_i32(v) result(t)
        integer(int64), intent(in) :: v
        integer(int64) :: u
        u = floor_mod(v, 2_int64 ** 32)                        ! low 32 bits as unsigned
        if (u >= 2_int64 ** 31) u = u - 2_int64 ** 32          ! map into int32 range: bit-preserving
        t = int(u, 4)
    end function truncate_i64_to_i32

    subroutine xc_take_i32(bytes, p, hi, wt, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int32), intent(out) :: val
        logical, intent(out) :: ok
        integer(int64) :: v
        call xc_take_i64(bytes, p, hi, wt, v, ok)
        val = truncate_i64_to_i32(v)                           ! low 32 bits, bit-preserving
    end subroutine xc_take_i32

    subroutine xc_take_u32(bytes, p, hi, wt, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int32), intent(out) :: val                     ! stored as int32 bit pattern
        logical, intent(out) :: ok
        call xc_take_i32(bytes, p, hi, wt, val, ok)            ! same truncation semantics
    end subroutine xc_take_u32

    subroutine xc_take_bool(bytes, p, hi, wt, val, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        logical, intent(out) :: val
        logical, intent(out) :: ok
        integer(int64) :: v
        call xc_take_i64(bytes, p, hi, wt, v, ok)
        val = (v /= 0_int64)
    end subroutine xc_take_bool

    subroutine xc_take_f64(bytes, p, hi, wt, x, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        real(real64), intent(out) :: x
        logical, intent(out) :: ok
        x = 0.0_real64
        if (wt == WT_F64) then
            call get_f64_at(bytes, p, hi, x, ok)
            if (ok) p = p + 8
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_f64

    subroutine xc_take_f32(bytes, p, hi, wt, x, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        real(real32), intent(out) :: x
        logical, intent(out) :: ok
        x = 0.0_real32
        if (wt == WT_F32) then
            call get_f32_at(bytes, p, hi, x, ok)
            if (ok) p = p + 4
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_f32

    subroutine xc_take_str(bytes, p, hi, wt, s, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        character(len=:), allocatable, intent(out) :: s
        logical, intent(out) :: ok
        integer :: lo, out_hi
        s = ""                                                 ! overwrite semantics (singular field)
        if (wt /= WT_LD) then
            call xc_skip_field(bytes, p, hi, wt, ok)
            return
        end if
        call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
        if (.not. ok) return
        if (out_hi > lo) then
            block
                character(len=out_hi - lo) :: tmp
                tmp = transfer(bytes(lo:out_hi-1), tmp)
                s = tmp
            end block
        end if
    end subroutine xc_take_str

    subroutine xc_take_msg(bytes, p, hi, wt, lo, out_hi, ok)
        ! yields the embedded sub-message window [lo, out_hi); caller recurses
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer, intent(out) :: lo, out_hi
        logical, intent(out) :: ok
        lo = 0; out_hi = -1
        if (wt /= WT_LD) then
            call xc_skip_field(bytes, p, hi, wt, ok)
            return
        end if
        call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
    end subroutine xc_take_msg

    ! ---- packed repeated decoders: accept both packed blobs and unpacked runs ----

    subroutine append_i32(arr, v)
        integer(int32), allocatable, intent(inout) :: arr(:)
        integer(int32), intent(in) :: v
        integer(int32), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)                     ! guard: unallocated <=> empty
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = v
        call move_alloc(grown, arr)
    end subroutine append_i32

    subroutine append_i64(arr, v)
        integer(int64), allocatable, intent(inout) :: arr(:)
        integer(int64), intent(in) :: v
        integer(int64), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)                     ! guard: unallocated <=> empty
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = v
        call move_alloc(grown, arr)
    end subroutine append_i64

    subroutine xc_take_packed_i32(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int32), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        integer :: lo, out_hi, q
        integer(int64) :: v
        ok = .true.
        if (wt == WT_LD) then
            call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
            if (.not. ok) return
            q = lo
            do while (q < out_hi)                              ! scan varints within the blob
                call xc_get_varint(bytes, q, out_hi, v, ok)
                if (.not. ok) return
                call append_i32(arr, truncate_i64_to_i32(v))
            end do
        else if (wt == WT_VARINT) then                         ! unpacked single element
            call xc_get_varint(bytes, p, hi, v, ok)
            if (.not. ok) return
            call append_i32(arr, truncate_i64_to_i32(v))
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_packed_i32

    subroutine xc_take_packed_u32(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int32), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        call xc_take_packed_i32(bytes, p, hi, wt, arr, ok)     ! bit-preserving truncation either way
    end subroutine xc_take_packed_u32

    subroutine xc_take_packed_i64(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int64), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        integer :: lo, out_hi, q
        integer(int64) :: v
        ok = .true.
        if (wt == WT_LD) then
            call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
            if (.not. ok) return
            q = lo
            do while (q < out_hi)
                call xc_get_varint(bytes, q, out_hi, v, ok)
                if (.not. ok) return
                call append_i64(arr, v)
            end do
        else if (wt == WT_VARINT) then
            call xc_get_varint(bytes, p, hi, v, ok)
            if (.not. ok) return
            call append_i64(arr, v)
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_packed_i64

    subroutine xc_take_packed_u64(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        integer(int64), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        call xc_take_packed_i64(bytes, p, hi, wt, arr, ok)
    end subroutine xc_take_packed_u64

    subroutine xc_take_packed_bool(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        logical, allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        integer :: lo, out_hi, m
        logical, allocatable :: tmp(:), grown(:)
        ok = .true.
        if (wt == WT_LD) then
            call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
            if (.not. ok) return
            if (out_hi == lo) return                           ! empty blob
            m = out_hi - lo                                    ! one byte per flag
            allocate(tmp(m))
            tmp = bytes(lo:out_hi-1) /= 0_int8
            grown = merge_alloc(arr, tmp)
            call move_alloc(grown, arr)
        else if (wt == WT_VARINT) then                         ! unpacked single element
            block
                integer(int64) :: v
                logical :: okv
                call xc_get_varint(bytes, p, hi, v, okv)
                if (.not. okv) then; ok = .false.; return; end if
                grown = merge_alloc(arr, [(v /= 0_int64)])
                call move_alloc(grown, arr)
            end block
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_packed_bool

    function merge_alloc(arr, tmp) result(grown)
        logical, allocatable, intent(in) :: arr(:)
        logical, intent(in) :: tmp(:)
        logical, allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)                     ! guard: unallocated <=> empty
        allocate(grown(m + size(tmp)))
        if (m > 0) grown(1:m) = arr
        grown(m+1:) = tmp
    end function merge_alloc

    subroutine xc_take_packed_f64(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        real(real64), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        integer :: lo, out_hi, m, i
        real(real64), allocatable :: tmp(:), grown(:)
        ok = .true.
        if (wt == WT_LD) then
            call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
            if (.not. ok) return
            if (out_hi == lo) return                           ! empty blob
            if (mod(out_hi - lo, 8) /= 0) then
                ok = .false.                                   ! malformed: not a multiple of 8 bytes
                return
            end if
            m = (out_hi - lo) / 8
            allocate(tmp(m))
            call probe_endian()
            if (host_le) then
                tmp = transfer(bytes(lo:out_hi-1), tmp)        ! single contiguous copy: fast path
            else
                do i = 1, m
                    call get_f64_at(bytes, lo + 8*(i-1), out_hi, tmp(i), ok)
                    if (.not. ok) return
                end do
            end if
            grown = merge_alloc_d(arr, tmp)
            call move_alloc(grown, arr)
        else if (wt == WT_F64) then                            ! unpacked single element
            block
                real(real64) :: x
                logical :: okx
                call get_f64_at(bytes, p, hi, x, okx)
                if (.not. okx) then; ok = .false.; return; end if
                p = p + 8
                grown = merge_alloc_d(arr, [x])
                call move_alloc(grown, arr)
            end block
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_packed_f64

    function merge_alloc_d(arr, tmp) result(grown)
        real(real64), allocatable, intent(in) :: arr(:)
        real(real64), intent(in) :: tmp(:)
        real(real64), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)                     ! guard: unallocated <=> empty
        allocate(grown(m + size(tmp)))
        if (m > 0) grown(1:m) = arr
        grown(m+1:) = tmp
    end function merge_alloc_d

    subroutine xc_take_packed_f32(bytes, p, hi, wt, arr, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(inout) :: p
        integer, intent(in) :: hi
        integer(int32), intent(in) :: wt
        real(real32), allocatable, intent(inout) :: arr(:)
        logical, intent(out) :: ok
        integer :: lo, out_hi, m, i
        real(real32), allocatable :: tmp(:), grown(:)
        ok = .true.
        if (wt == WT_LD) then
            call xc_get_ld(bytes, p, hi, lo, out_hi, ok)
            if (.not. ok) return
            if (out_hi == lo) return
            if (mod(out_hi - lo, 4) /= 0) then
                ok = .false.
                return
            end if
            m = (out_hi - lo) / 4
            allocate(tmp(m))
            call probe_endian()
            if (host_le) then
                tmp = transfer(bytes(lo:out_hi-1), tmp)
            else
                do i = 1, m
                    call get_f32_at(bytes, lo + 4*(i-1), out_hi, tmp(i), ok)
                    if (.not. ok) return
                end do
            end if
            grown = merge_alloc_f(arr, tmp)
            call move_alloc(grown, arr)
        else if (wt == WT_F32) then
            block
                real(real32) :: x
                logical :: okx
                call get_f32_at(bytes, p, hi, x, okx)
                if (.not. okx) then; ok = .false.; return; end if
                p = p + 4
                grown = merge_alloc_f(arr, [x])
                call move_alloc(grown, arr)
            end block
        else
            call xc_skip_field(bytes, p, hi, wt, ok)
        end if
    end subroutine xc_take_packed_f32

    function merge_alloc_f(arr, tmp) result(grown)
        real(real32), allocatable, intent(in) :: arr(:)
        real(real32), intent(in) :: tmp(:)
        real(real32), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)                     ! guard: unallocated <=> empty
        allocate(grown(m + size(tmp)))
        if (m > 0) grown(1:m) = arr
        grown(m+1:) = tmp
    end function merge_alloc_f

    subroutine xc_str_append(arr, s)
        ! append one string element to a repeated-string array; unallocated s
        ! contributes a zero-length element (list length is semantic)
        type(xc_str), allocatable, intent(inout) :: arr(:)
        character(len=:), allocatable, intent(in) :: s
        type(xc_str), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr                           ! deep copy via intrinsic assignment
        if (allocated(s)) then
            grown(m + 1)%s = s
        else
            grown(m + 1)%s = ""
        end if
        call move_alloc(grown, arr)
    end subroutine xc_str_append

    subroutine xc_put_str_elem(buf, fnum, elem)
        ! Emit one element of a repeated-string field. Unlike scalar strings,
        ! repeated elements are always emitted (list length is semantic), even
        ! when empty.
        type(xc_buf), intent(inout) :: buf
        integer(int32), intent(in) :: fnum
        type(xc_str), intent(in) :: elem
        integer(int8), allocatable :: blk(:)
        integer :: n
        call xc_put_tag(buf, fnum, WT_LD)
        n = 0
        if (allocated(elem%s)) n = len(elem%s)
        call xc_put_varint(buf, int(n, 8))
        if (n > 0) then
            blk = transfer(elem%s, blk)
            call buf_append(buf, blk)
        end if
    end subroutine xc_put_str_elem

    ! ========================================================================
    !  file I/O for byte images
    ! ========================================================================

    subroutine xc_write_file(path, buf, ierr)
        character(len=*), intent(in) :: path
        type(xc_buf), intent(in) :: buf
        integer, intent(out) :: ierr
        integer :: u
        ierr = 0
        open(newunit=u, file=path, form='unformatted', access='stream', &
             action='write', status='replace', iostat=ierr)
        if (ierr /= 0) return
        if (buf%n > 0) write(u, iostat=ierr) buf%b(1:buf%n)
        close(u)
    end subroutine xc_write_file

    subroutine xc_read_file(path, buf, ierr)
        character(len=*), intent(in) :: path
        type(xc_buf), intent(inout) :: buf
        integer, intent(out) :: ierr
        integer :: u, sz
        call xc_buf_reset(buf)
        inquire(file=path, size=sz, iostat=ierr)               ! F2008 SIZE specifier
        if (ierr /= 0) return
        if (sz > 0) allocate(buf%b(sz))
        buf%n = sz
        open(newunit=u, file=path, form='unformatted', access='stream', &
             action='read', status='old', iostat=ierr)
        if (ierr /= 0) return
        if (sz > 0) read(u, iostat=ierr) buf%b(1:sz)
        close(u)
    end subroutine xc_read_file

end module xc_wire
