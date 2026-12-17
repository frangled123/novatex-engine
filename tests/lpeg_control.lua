-- SPDX-License-Identifier: GPL-2.0-or-later
-- Run with the pinned engine in --luaonly mode. No file inputs.
local P, S, C, Cp, Cmt = lpeg.P, lpeg.S, lpeg.C, lpeg.Cp, lpeg.Cmt
local function span(stop) return (P(1) - P(stop))^0 end

if os.getenv("NV17_COST") == "1" then
    -- Process CPU for complete batches, including the Lua loop and calls.
    local function batch(n, f)
        collectgarbage("collect")
        local start = os.clock()
        for i = 1, n do f(i) end
        print(n, math.floor((os.clock() - start) * 1e6 + .5))
    end
    batch(50000, function(i) assert(span(string.char(i % 256)):match("") == 1) end)
    local scan = span("\0")
    for _, length in ipairs{0, 1, 4, 16, 64, 2048, 65536} do
        local s = ("x"):rep(length) .. "\0"
        assert(scan:match(s) == length + 1)
        batch(math.min(300000, math.floor(33554432 / #s)),
              function() assert(scan:match(s) == length + 1) end)
    end
    return
end

local checked, events = 0, 0
for value = 0, 255 do
    local stop = string.char(value)
    local fill = string.char((value + 1) % 256)
    local scan = span(stop)
    local record = Cp() * C(scan) * Cp()
    local function verify(s, i)
        local first = i > 0 and math.min(i, #s+1) or math.max(1, #s+1+i)
        local last = s:find(stop, first, true) or #s+1
        local a, text, b = record:match(s, i)
        assert(a == first and b == last and text == s:sub(first, last-1))
        assert(scan:match(s, i) == last)
        checked = checked + 1
    end
    local mixed = stop .. "\0" .. fill:rep(30) .. stop .. "\255\0" .. fill
    for i = -#mixed-2, #mixed+3 do verify(mixed, i) end
    for _, n in ipairs{0, 1, 2, 7, 8, 15, 16, 31, 32, 63, 64, 127, 128, 255, 256,
                       4095, 4096, 4097, 65536} do
        local prefix = fill:rep(n)
        verify(prefix, 1)
        verify(prefix .. stop .. fill, 1)
        verify(stop .. prefix .. stop, 2)
    end
    -- Undo captured results on backtracking, but do not undo Lua side effects.
    local subject = fill:rep(5) .. stop
    local log = ""
    local function action(id)
        return Cmt(C(scan) * Cp(), function(s, pos, text, at)
            assert(s == subject and at == 6 and pos == at and text == fill:rep(5))
            log = log .. id
            events = events + 1
            return pos, id, text
        end)
    end
    local choice = (action("A") * P(fill) + action("B") * P(stop)) * Cp()
    local id, text, last = choice:match(subject)
    assert(log == "AB" and id == "B" and text == fill:rep(5) and last == 7)
    assert((scan * P(stop)):match(fill) == nil)
    assert(((P(1)-S(stop..fill))^0):match(subject) == 1)
    assert((P(1)^0):match(subject) == 7)
    assert((P(fill)^0):match(subject) == 6)
end
local function bad(fn, message)
    local ok, err = pcall(fn)
    assert(not ok and err:find(message, 1, true))
    print(err)
end
bad(function() Cmt(span("!"), function() return 1 end):match("a!") end, "invalid position")
bad(function() Cmt(span("\0"), function() error("callback sentinel") end):match("ab\0") end,
    "callback sentinel")
bad(function() span("a"):match({}) end, "string expected")
assert(span("\0"):match("again\0") == 6)
print("checked", checked, "events", events)
