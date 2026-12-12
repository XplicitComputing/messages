#!/usr/bin/env python3
"""
gen_fortran.py -- emit Fortran 2008 bindings from the XC-Messages *.proto schema.

Messages (XC-Messages by Xplicit Computing) distributes four proto definitions:
    vector.proto   -> data plane      (*.xco)
    spatial.proto  -> geometry plane  (*.xcg)
    meta.proto     -> client plane    (*.xcm)
    concept.proto  -> system plane    (*.xcs)

This generator plays the role protoc plays for other languages: it reads the
schema and emits typed Fortran modules layered over the hand-written xc_wire
codec (protobuf binary wire format, byte-exact with libprotobuf).

Layering mirrors the proto import graph:
    xc_wire  <-  xc_vector  <-  xc_spatial  <-  xc_meta  <-  xc_concept
plus the xc_messages facade exposing generic xc_save / xc_load.

Usage:  python3 gen_fortran.py <proto_dir> <out_dir>

SPDX-License-Identifier: BSD-3-Clause
"""

import re
import sys
import os

# --------------------------------------------------------------------------
# schema parsing
# --------------------------------------------------------------------------

PROTO_ORDER = ["vector.proto", "spatial.proto", "meta.proto", "concept.proto"]
MODULE_OF_PROTO = {
    "vector.proto":  "xc_vector",
    "spatial.proto": "xc_spatial",
    "meta.proto":    "xc_meta",
    "concept.proto": "xc_concept",
}

# proto scalar type -> (fortran declaration kind, signedness)
SCALAR_KINDS = {
    "string": ("string", None),
    "bytes":  ("string", None),          # bytes carried as opaque character data
    "bool":   ("bool",   None),
    "int32":  ("i32", True),
    "sint32": ("i32", True),
    "sfixed32": ("i32", True),
    "uint32": ("u32", False),
    "fixed32": ("u32", False),
    "int64":  ("i64", True),
    "sint64": ("i64", True),
    "sfixed64": ("i64", True),
    "uint64": ("u64", False),
    "fixed64": ("u64", False),
    "float":  ("f32", None),
    "double": ("f64", None),
}

FIELD_RE = re.compile(
    r"^\s*(repeated\s+)?([A-Za-z_][A-Za-z_0-9.]*)\s+([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(\d+)\s*(?:\[([^\]]*)\])?\s*;\s*$"
)


def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def parse_proto(path):
    """Return (imports, {message_name: [field dicts]}) from one .proto file."""
    text = strip_comments(open(path).read())
    imports = re.findall(r'import\s+"([^"]+)"\s*;', text)

    messages = {}
    for m in re.finditer(r"message\s+(\w+)\s*\{", text):
        name = m.group(1)
        # brace-match the body
        depth = 0
        start = m.end() - 1
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    body = text[start + 1:i]
                    break
        fields = []
        for line in body.splitlines():
            line = line.strip()
            if not line or line.startswith("reserved") or line.startswith("option"):
                continue
            fm = FIELD_RE.match(line)
            if not fm:
                continue
            repeated = bool(fm.group(1))
            ptype = fm.group(2)
            fname = fm.group(3)
            fnum = int(fm.group(4))
            fields.append({
                "name": fname, "number": fnum, "type": ptype,
                "repeated": repeated,
            })
        messages[name] = fields
    return imports, messages


class Field:
    def __init__(self, d, enclosing):
        self.name = d["name"]
        self.number = d["number"]
        self.ptype = d["type"]
        self.repeated = d["repeated"]
        if self.ptype in SCALAR_KINDS:
            self.kind = SCALAR_KINDS[self.ptype][0]
            self.signed = SCALAR_KINDS[self.ptype][1]
            self.msg_type = None
        else:
            self.kind = "msg"
            self.signed = None
            self.msg_type = self.ptype
        self.recursive = (self.kind == "msg" and self.ptype == enclosing)

    # ---- codec selection -------------------------------------------------
    def put_fn(self):
        if self.kind == "string":
            return "xc_put_str_field"
        if self.repeated:
            return {
                "i32": "xc_put_packed_i32_field", "u32": "xc_put_packed_u32_field",
                "i64": "xc_put_packed_i64_field", "u64": "xc_put_packed_u64_field",
                "bool": "xc_put_packed_bool_field",
                "f32": "xc_put_packed_f32_field", "f64": "xc_put_packed_f64_field",
            }[self.kind]
        return {
            "i32": "xc_put_i32_field", "u32": "xc_put_u32_field",
            "i64": "xc_put_i64_field", "u64": "xc_put_u64_field",
            "bool": "xc_put_bool_field", "f32": "xc_put_f32_field",
            "f64": "xc_put_f64_field",
        }[self.kind]

    def take_fn(self):
        if self.kind == "string":
            return "xc_take_str"             # scalar strings; repeated handled specially
        if self.repeated:
            return {
                "i32": "xc_take_packed_i32", "u32": "xc_take_packed_u32",
                "i64": "xc_take_packed_i64", "u64": "xc_take_packed_u64",
                "bool": "xc_take_packed_bool",
                "f32": "xc_take_packed_f32", "f64": "xc_take_packed_f64",
            }[self.kind]
        return {
            "i32": "xc_take_i32", "u32": "xc_take_u32",
            "i64": "xc_take_i64", "u64": "xc_take_u64",
            "bool": "xc_take_bool", "f32": "xc_take_f32", "f64": "xc_take_f64",
        }[self.kind]

    def decl(self):
        """Fortran component declaration line."""
        if self.kind == "string":
            if self.repeated:
                # wrapper array: gfortran mis-handles direct element assignment
                # on allocatable deferred-length character arrays
                return f"type(xc_str), allocatable :: {self.name}(:)"
            return f"character(len=:), allocatable :: {self.name}"
        if self.repeated and self.kind == "msg":
            if self.recursive:
                return f"type({self.msg_type}), pointer :: {self.name}(:) => null()"
            return f"type({self.msg_type}), allocatable :: {self.name}(:)"
        if not self.repeated and self.kind == "msg":
            if self.recursive:
                return f"type({self.msg_type}), pointer :: {self.name} => null()"
            return f"type({self.msg_type}) :: {self.name}"
        base = {
            "bool": "logical", "i32": "integer(int32)", "u32": "integer(int32)",
            "i64": "integer(int64)", "u64": "integer(int64)",
            "f32": "real(real32)", "f64": "real(real64)",
        }[self.kind]
        init = {
            "bool": " = .false.", "i32": " = 0", "u32": " = 0",
            "i64": " = 0_int64", "u64": " = 0_int64",
            "f32": " = 0.0_real32", "f64": " = 0.0_real64",
        }[self.kind]
        if self.repeated:
            return f"{base}, allocatable :: {self.name}(:)"
        return f"{base} :: {self.name}{init}"


class Message:
    def __init__(self, name, proto_file, field_dicts):
        self.name = name
        self.proto = proto_file
        self.module = MODULE_OF_PROTO[proto_file]
        self.fields = [Field(d, name) for d in field_dicts]

    @property
    def prefix(self):
        return self.name.lower()

    def needs_scratch(self):
        return any(f.kind == "msg" for f in self.fields)


# --------------------------------------------------------------------------
# emission helpers
# --------------------------------------------------------------------------

def banner(proto_files):
    return f"""!----------------------------------------------------------------------------!--
!  GENERATED FILE -- do not edit by hand.                                     !
!                                                                              !
!  Fortran bindings emitted by tools/gen_fortran.py from the XC-Messages       !
!  schema: {', '.join(proto_files)}{' ' * max(1, 46 - sum(len(p) for p in proto_files) - 2*(len(proto_files)-1))}!
!                                                                              !
!  MESSAGES(TM) by XPLICIT COMPUTING, INC                                      !
!  Copyright 2020-2023 Xplicit Computing, Inc.                                 !
!  SPDX-License-Identifier: BSD-3-Clause                                       !
!----------------------------------------------------------------------------!--
"""


def emit_type(msg):
    lines = [f"    type, public :: {msg.name}"]
    for f in msg.fields:
        comment = ""
        if f.kind == "msg" and not f.repeated:
            comment = f"  ! embedded {f.msg_type}"
        elif f.repeated and f.kind == "msg":
            comment = f"  ! repeated {f.msg_type}"
        lines.append(f"        {f.decl()}{comment}")
    lines.append(f"    end type {msg.name}")
    return "\n".join(lines)


def emit_clear(msg):
    p = msg.prefix
    body = []
    for f in msg.fields:
        n = f.name
        if f.kind == "string":
            body.append(f"        if (allocated(msg%{n})) deallocate(msg%{n})")
        elif f.repeated and f.kind == "msg":
            if f.recursive:
                body.append(f"        if (associated(msg%{n})) deallocate(msg%{n})")
            else:
                body.append(f"        if (allocated(msg%{n})) deallocate(msg%{n})")
        elif not f.repeated and f.kind == "msg":
            if f.recursive:
                body.append(f"        if (associated(msg%{n})) deallocate(msg%{n})")
            else:
                body.append(f"        call {f.msg_type.lower()}_clear(msg%{n})")
        elif f.repeated:
            # repeated scalar arrays: deallocate (scalar assignment is invalid)
            body.append(f"        if (allocated(msg%{n})) deallocate(msg%{n})")
        elif f.kind == "bool":
            body.append(f"        msg%{n} = .false.")
        elif f.kind in ("i32", "u32"):
            body.append(f"        msg%{n} = 0")
        elif f.kind in ("i64", "u64"):
            body.append(f"        msg%{n} = 0_int64")
        elif f.kind == "f32":
            body.append(f"        msg%{n} = 0.0_real32")
        elif f.kind == "f64":
            body.append(f"        msg%{n} = 0.0_real64")
    return f"""
    subroutine {p}_clear(msg)
        type({msg.name}), intent(inout) :: msg
{chr(10).join(body)}
    end subroutine {p}_clear
"""


def emit_is_empty(msg):
    """Presence test: a message is empty iff every field holds its proto3 default.

    Each non-default check flips `empty` to .false. and exits early; the nested
    if-guard pattern keeps size() away from unallocated arrays (compiler quirk).
    """
    p = msg.prefix
    body = []

    def flip(cond):
        body.append("        if (" + cond + ") then")
        body.append("            empty = .false.")
        body.append("            return")
        body.append("        end if")

    for f in msg.fields:
        n = f.name
        if f.repeated and f.kind == "string":
            # repeated strings: presence is the list itself (elements may be empty)
            body.append(f"        if (allocated(msg%{n})) then")
            body.append(f"            if (size(msg%{n}) > 0) then")
            body.append(f"                empty = .false.")
            body.append(f"                return")
            body.append(f"            end if")
            body.append(f"        end if")
        elif f.kind == "string":
            flip(f"xc_str_len(msg%{n}) > 0")
        elif f.repeated and f.kind == "msg":
            guard = "associated" if f.recursive else "allocated"
            body.append(f"        if ({guard}(msg%{n})) then")
            body.append(f"            empty = .false.")
            body.append(f"            return")
            body.append(f"        end if")
        elif not f.repeated and f.kind == "msg":
            if f.recursive:
                flip(f"associated(msg%{n})")
            else:
                flip(f".not. {f.msg_type.lower()}_is_empty(msg%{n})")
        elif f.repeated:
            body.append(f"        if (allocated(msg%{n})) then")
            body.append(f"            if (size(msg%{n}) > 0) then")
            body.append(f"                empty = .false.")
            body.append(f"                return")
            body.append(f"            end if")
            body.append(f"        end if")
        elif f.kind == "bool":
            flip(f"msg%{n}")
        elif f.kind in ("i32", "u32"):
            flip(f"msg%{n} /= 0")
        elif f.kind in ("i64", "u64"):
            flip(f"msg%{n} /= 0_int64")
        elif f.kind == "f32":
            flip(f"msg%{n} /= 0.0_real32")
        elif f.kind == "f64":
            flip(f"msg%{n} /= 0.0_real64")
    return f"""
    logical pure function {p}_is_empty(msg) result(empty)
        type({msg.name}), intent(in) :: msg
        empty = .true.
{chr(10).join(body)}
    end function {p}_is_empty
"""


def emit_append_alloc(msg):
    """Append helper: allocatable-array variant (non-recursive storage)."""
    p = msg.prefix
    return f"""
    subroutine {p}_append(arr, elem)
        type({msg.name}), allocatable, intent(inout) :: arr(:)
        type({msg.name}), intent(in) :: elem
        type({msg.name}), allocatable :: grown(:)
        integer :: m
        m = 0
        if (allocated(arr)) m = size(arr)
        allocate(grown(m + 1))
        if (m > 0) grown(1:m) = arr
        grown(m + 1) = elem
        call move_alloc(grown, arr)
    end subroutine {p}_append
"""


def emit_append_ptr(msg):
    """Append helper: pointer-array variant (self-referential storage).

    The target is heap-allocated here and the association transfers out via
    'arr => grown'; pointer targets persist beyond the subprogram, so this is
    safe (unlike returning addresses of automatic objects).
    """
    p = msg.prefix
    return f"""
    subroutine {p}_append_ptr(arr, elem)
        type({msg.name}), pointer :: arr(:)
        type({msg.name}), intent(in) :: elem
        type({msg.name}), pointer :: grown(:)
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
    end subroutine {p}_append_ptr
"""


def emit_encode(msg):
    p = msg.prefix
    body = []
    loops = []          # (counter_name, field) pairs needing local counters
    for f in msg.fields:
        n = f.name
        num = f.number
        if f.kind == "msg" and not f.repeated:
            tp = f.msg_type.lower()
            if f.recursive:
                body.append(f"""        if (associated(msg%{n})) then
            call xc_buf_reset(sb)
            call {tp}_encode(msg%{n}, sb)
            call xc_put_msg_field(buf, {num}, sb)
        end if""")
            else:
                body.append(f"""        if (.not. {tp}_is_empty(msg%{n})) then
            call xc_buf_reset(sb)
            call {tp}_encode(msg%{n}, sb)
            call xc_put_msg_field(buf, {num}, sb)
        end if""")
        elif f.repeated and f.kind == "msg":
            tp = f.msg_type.lower()
            cnt = f"n_{n}"
            loops.append((cnt, f))
            guard = "associated" if f.recursive else "allocated"
            body.append(f"""        if ({guard}(msg%{n})) then
            do i = 1, {cnt}
                call xc_buf_reset(sb)
                call {tp}_encode(msg%{n}(i), sb)
                call xc_put_msg_field(buf, {num}, sb)
            end do
        end if""")
        elif f.repeated and f.kind == "string":
            cnt = f"n_{n}"
            loops.append((cnt, f))
            body.append(f"""        do i = 1, {cnt}
            call xc_put_str_elem(buf, {num}, msg%{n}(i))
        end do""")
        elif f.repeated:
            # guard: never pass an unallocated array to an assumed-shape dummy
            # (gfortran yields garbage descriptors for unallocated components)
            body.append(f"        if (allocated(msg%{n})) call {f.put_fn()}(buf, {num}, msg%{n})")
        else:
            body.append(f"        call {f.put_fn()}(buf, {num}, msg%{n})")

    decl_lines = []      # declarations must precede executable statements
    init_lines = []
    if msg.needs_scratch():
        decl_lines.append("        type(xc_buf) :: sb")
    if loops:
        decl_lines.append("        integer :: i")
    for cnt, f in loops:
        decl_lines.append(f"        integer :: {cnt}")
        guard = "associated" if f.recursive else "allocated"
        init_lines.append(f"        {cnt} = 0")
        init_lines.append(f"        if ({guard}(msg%{f.name})) {cnt} = size(msg%{f.name})")

    rec = "recursive " if any(f.recursive for f in msg.fields) else ""
    return f"""
    {rec}subroutine {p}_encode(msg, buf)
        type({msg.name}), intent(in) :: msg
        type(xc_buf), intent(inout) :: buf
{chr(10).join(decl_lines)}
{chr(10).join(init_lines)}
{chr(10).join(body)}
    end subroutine {p}_encode
"""


def emit_parse(msg):
    p = msg.prefix
    has_msg_fields = any(f.kind == "msg" for f in msg.fields)
    tlo_thi_decl = ", tlo, thi" if has_msg_fields else ""
    cases = []
    for f in msg.fields:
        n = f.name
        num = f.number
        if f.kind == "msg" and not f.repeated:
            tp = f.msg_type.lower()
            if f.recursive:
                cases.append(f"""            case ({num})  ! {n} : {f.ptype}
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    if (.not. associated(msg%{n})) allocate(msg%{n})
                    call {tp}_parse(bytes, tlo, thi, msg%{n}, ok2)
                end if""")
            else:
                cases.append(f"""            case ({num})  ! {n} : {f.ptype}
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) call {tp}_parse(bytes, tlo, thi, msg%{n}, ok2)""")
        elif f.repeated and f.kind == "msg":
            tp = f.msg_type.lower()
            suffix = "_append_ptr" if f.recursive else "_append"
            cases.append(f"""            case ({num})  ! {n} : repeated {f.ptype}
                call xc_take_msg(bytes, p, hi, wt, tlo, thi, ok2)
                if (ok2) then
                    block
                        type({f.msg_type}) :: elem
                        logical :: oko
                        call {tp}_parse(bytes, tlo, thi, elem, oko)
                        if (oko) then
                            call {tp}{suffix}(msg%{n}, elem)
                        else
                            ok2 = .false.
                        end if
                    end block
                end if""")
        elif f.repeated and f.kind == "string":
            cases.append(f"""            case ({num})  ! {n} : repeated string
                block
                    character(len=:), allocatable :: tmp
                    call xc_take_str(bytes, p, hi, wt, tmp, ok2)
                    if (ok2) call xc_str_append(msg%{n}, tmp)
                end block""")
        else:
            cases.append(f"""            case ({num})  ! {n} : {f.ptype}
                call {f.take_fn()}(bytes, p, hi, wt, msg%{n}, ok2)""")

    rec = "recursive " if any(f.recursive for f in msg.fields) else ""
    return f"""
    {rec}subroutine {p}_parse(bytes, lo, hi, msg, ok)
        integer(int8), intent(in) :: bytes(:)
        integer, intent(in) :: lo, hi
        type({msg.name}), intent(inout) :: msg
        logical, intent(out) :: ok
        integer :: p, fnum, wt{tlo_thi_decl}
        logical :: ok2
        ok = .true.
        p = lo
        do while (p < hi)
            call xc_get_tag(bytes, p, hi, fnum, wt, ok2)
            if (.not. ok2) exit
            select case (fnum)
{chr(10).join(cases)}
            case default
                call xc_skip_field(bytes, p, hi, wt, ok2)   ! forward compatibility
            end select
            if (.not. ok2) then
                ok = .false.
                exit
            end if
        end do
    end subroutine {p}_parse
"""


def emit_save_load(msg):
    p = msg.prefix
    return f"""
    subroutine {p}_save(path, msg, ierr)
        character(len=*), intent(in) :: path
        type({msg.name}), intent(in) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        call xc_buf_reset(buf)
        call {p}_encode(msg, buf)
        call xc_write_file(path, buf, ierr)
    end subroutine {p}_save

    subroutine {p}_load(path, msg, ierr)
        character(len=*), intent(in) :: path
        type({msg.name}), intent(inout) :: msg
        integer, intent(out) :: ierr
        type(xc_buf) :: buf
        logical :: ok
        call xc_read_file(path, buf, ierr)
        if (ierr /= 0) return
        call {p}_clear(msg)
        if (buf%n > 0) then
            call {p}_parse(buf%b, 1, buf%n + 1, msg, ok)   ! hi is exclusive
            if (.not. ok) ierr = -1
        end if
    end subroutine {p}_load
"""


def wrap_public(prefix, names, width=96):
    """Emit a public statement with & continuations (keeps lines readable).

    Wrap boundaries keep the comma (', &') so the spliced name-list stays valid.
    """
    lines, cur = [], prefix
    for name in names:
        if cur == prefix:
            cur += name
            continue
        add = ", " + name
        if len(cur) + len(add) > width:
            lines.append(cur + ", &")
            cur = "    " + name
        else:
            cur += add
    if cur.strip():
        lines.append(cur)
    return "\n".join(lines)


def emit_module(messages, proto_file):
    mod = MODULE_OF_PROTO[proto_file]
    msgs = [m for m in messages if m.proto == proto_file]

    # dependencies: other schema modules referenced by these messages
    deps = set()
    for m in msgs:
        for f in m.fields:
            if f.kind == "msg":
                dep_mod = TYPE_MODULE[f.msg_type]
                if dep_mod != mod:
                    deps.add(dep_mod)

    uses = ["    use, intrinsic :: iso_fortran_env, only: int8, int32, int64, real32, real64",
            "    use xc_wire"]
    for d in sorted(deps):
        uses.append(f"    use {d}")

    type_names = [m.name for m in msgs]
    sub_names = []
    for m in msgs:
        p = m.prefix
        sub_names += [f"{p}_clear", f"{p}_is_empty", f"{p}_append",
                      f"{p}_encode", f"{p}_parse", f"{p}_save", f"{p}_load"]
        if any(f.recursive for f in m.fields):
            sub_names.append(f"{p}_append_ptr")

    parts = [banner([proto_file]),
             f"module {mod}",
             "\n".join(uses),
             "    implicit none",
             "    private",
             "",
             wrap_public("    public :: ", type_names),
             wrap_public("    public :: ", sub_names),
             ""]

    # section 1: all type definitions (specification part; types reference each other)
    parts.append("! ------------------------------------------------------------------")
    parts.append("!  message types (field layout mirrors the proto definition)")
    parts.append("! ------------------------------------------------------------------")
    for m in msgs:
        parts.append(emit_type(m))
        parts.append("")

    parts.append("    contains")
    parts.append("")

    # section 2: accessors, grouped per message
    parts.append("! ------------------------------------------------------------------")
    parts.append("!  accessors: clear / is_empty / append / encode / parse / save / load")
    parts.append("! ------------------------------------------------------------------")
    for m in msgs:
        parts.append(f"! ---- {m.name} (field numbers per {proto_file}) ----")
        parts.append(emit_clear(m))
        parts.append(emit_is_empty(m))
        parts.append(emit_append_alloc(m))
        if any(f.recursive for f in m.fields):
            parts.append(emit_append_ptr(m))
        parts.append(emit_encode(m))
        parts.append(emit_parse(m))
        parts.append(emit_save_load(m))

    parts.append(f"end module {mod}")
    return "\n".join(parts)


def emit_facade(messages):
    mods = [MODULE_OF_PROTO[p] for p in PROTO_ORDER]
    save_names = [f"{m.name.lower()}_save" for m in messages]
    load_names = [f"{m.name.lower()}_load" for m in messages]

    # reference the already use-associated module procedures (module procedure,
    # not module subroutine -- re-declaring would change their attributes)
    iface_save = wrap_public("        module procedure", save_names, width=88)
    iface_load = wrap_public("        module procedure", load_names, width=88)

    return banner(PROTO_ORDER) + f"""module xc_messages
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
{iface_save}
    end interface xc_save

    interface xc_load
{iface_load}
    end interface xc_load

end module xc_messages
"""


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

TYPE_MODULE = {}          # message name -> defining module
ALL_MESSAGES = []         # ordered Message objects


def main():
    proto_dir = sys.argv[1] if len(sys.argv) > 1 else "proto"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "src"

    # pass 1: collect all messages and their defining modules
    raw = {}
    for pf in PROTO_ORDER:
        _, msgs = parse_proto(os.path.join(proto_dir, pf))
        raw[pf] = msgs
        for name in msgs:
            if name in TYPE_MODULE:
                sys.exit(f"duplicate message name across protos: {name}")
            TYPE_MODULE[name] = MODULE_OF_PROTO[pf]

    # pass 2: build Message objects (fields resolve types globally)
    for pf in PROTO_ORDER:
        for name, fields in raw[pf].items():
            ALL_MESSAGES.append(Message(name, pf, fields))

    # sanity: every message-typed field must resolve
    for m in ALL_MESSAGES:
        for f in m.fields:
            if f.kind == "msg" and f.msg_type not in TYPE_MODULE:
                sys.exit(f"{m.name}.{f.name}: unknown type {f.msg_type}")

    # emit one module per proto file
    for pf in PROTO_ORDER:
        code = emit_module(ALL_MESSAGES, pf)
        path = os.path.join(out_dir, MODULE_OF_PROTO[pf] + ".f90")
        with open(path, "w") as fh:
            fh.write(code)
        print(f"wrote {path}")

    # emit facade
    path = os.path.join(out_dir, "xc_messages.f90")
    with open(path, "w") as fh:
        fh.write(emit_facade(ALL_MESSAGES))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
