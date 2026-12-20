# SPDX-License-Identifier: GPL-2.0-or-later
"""One reviewed profile. Only imported on supported native hosts."""
if __package__:
    from . import adaptive25, dependencies, verify25
else:
    import adaptive25
    import dependencies
    import verify25

WINDOW = 256 << 10
BINARY = "53b3f1cb780b6f9628946c4ea2d18085e1acacd9ff281060e91b9a69220d2760"
STOCK = "a42d5f5f1aa57b538abbc7b9c24c64792fe7aae2c1f0a0eb16fbd2f2498f2a28"
LEDGER = "f11dfb3b840af559bb4bcefce953d033e24f262218f53fbdba0d3fea135a62a2"


def verify(twins, directory):
    record = verify25.build.verify(twins, directory)
    verify25.need(not record["audit"] and (record["binary"], record["ledger"], record["erased"])
                  == (BINARY, LEDGER, STOCK), "Unreviewed engine, ledger or reference")
    return record


class Window(dependencies.Monitor):
    """Keep the original proof. Bound the extra copy while checking writable files."""
    scratch = None

    def compare(self, stream, expected):
        if len(expected) < WINDOW:
            return super().compare(stream, expected)
        if self.scratch is None:
            self.scratch = memoryview(bytearray(WINDOW))
        self.stats["window_bytes"] = self.stats.get("window_bytes", 0) + len(expected)
        # A short read is not EOF. Always inspect the final byte and probe
        # past the expected end, even for an integral number of blocks.
        offset = 0
        while offset < len(expected):
            n = stream.readinto(self.scratch)
            if not n or not expected.startswith(self.scratch[:n], offset):
                return False
            offset += n
        return stream.read(1) == b""

    def close(self):
        self.scratch = None
        super().close()


class Candidate(adaptive25.Bounded):
    monitor_class = Window


if __name__ == "__main__":
    parser = verify25.old.arguments()
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    (verify25.safeguards if args.controls else verify25.run)(args, Candidate)
