!----------------------------------------------------------------------------!--
!  hello_vector.f90 -- Fortran port of the XC-Messages C++ hello_vector example.
!
!  Demonstrates the canonical data-plane workflow:
!    assign a Vector64 -> save to file-and-wire -> load back -> consume values.
!
!  The saved file is byte-compatible with every protoc-generated binding
!  (C++, Python, Java, ...): open it with the Python editor apps or any
!  protobuf reader against vector.proto.
!
!  SPDX-License-Identifier: BSD-3-Clause
!----------------------------------------------------------------------------!--
program hello_vector
    use, intrinsic :: iso_fortran_env, only: int32, int64, real64
    use xc_messages                       ! whole schema + generic xc_save/xc_load
    implicit none

    type(Vector64) :: msg, loaded
    character(len=*), parameter :: path = "hello.xco"
    integer :: ierr
    integer :: n, i
    real(real64) :: pos(3)                ! local geometry in metres (SI)

    ! ---- assign: build the message ----------------------------------------
    pos = [1.0_real64, 2.0_real64, 3.0_real64]

    msg%name = "Position"                 ! deferred-length string component
    msg%components = 3                    ! xyz per node
    msg%interleaved = .true.
    msg%units = "m"                       ! SI length
    msg%comment = "hello from Fortran"
    msg%revision%major_rev = 1_int64      ! embedded sub-message, set in place
    msg%revision%minor_rev = 0_int64

    allocate(msg%values(3))
    msg%values = pos                      ! packed repeated field: one contiguous copy

    ! ---- save: serialize to file-and-wire ----------------------------------
    call xc_save(path, msg, ierr)         ! generic interface dispatches on type
    if (ierr /= 0) then
        print *, "save failed, ierr =", ierr
        stop 1
    end if
    print *, "saved ", path

    ! ---- load: deserialize from file-and-wire ------------------------------
    call xc_load(path, loaded, ierr)
    if (ierr /= 0) then
        print *, "load failed, ierr =", ierr
        stop 1
    end if

    ! ---- access: consume the values ----------------------------------------
    n = size(loaded%values)
    print *, "loaded '", trim(loaded%name), "' components =", loaded%components
    print *, "units =", trim(loaded%units), " revision =", &
        loaded%revision%major_rev, ".", loaded%revision%minor_rev
    do i = 1, n / loaded%components       ! node loop over interleaved xyz
        print *, "node ", i - 1, ": (", &
            loaded%values(3*(i-1) + 1), ",", &
            loaded%values(3*(i-1) + 2), ",", &
            loaded%values(3*(i-1) + 3), ")"
    end do

end program hello_vector
