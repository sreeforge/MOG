// SPDX-License-Identifier: Apache-2.0
// Independent, fixed-storage check for one MOG panel exercise. No transport,
// device commands, filesystem arguments or scripting. Input is untrusted.
// Max UPS ticks = 10^8 * 60 * 1000 * 1000 = 6e15. Max fuel ticks = 6e13.
// Max sum of deficits = 12 * 10^8 W * 120 minutes. All fit in uint64_t.
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <span>
#include <string_view>
#include <utility>

namespace {
using Text = std::string_view;
using U = std::uint64_t;
constexpr U watts = 100'000'000;
constexpr U max_loads = 12;
constexpr std::size_t bytes = 65'536;

[[noreturn]] void withhold() noexcept {
    std::fputs("Withheld. Review the version, case and interval balances.\n", stderr);
    std::exit(2);
}

void check(bool condition) noexcept {
    if (!condition) withhold();
}

// Accept only the canonical, single-space, LF-terminated grammar.
class Reader {
    Text input;
    bool ended = false;

  public:
    explicit Reader(Text text) : input(text) {}

    Text word() noexcept {
        check(!ended);
        const auto n = input.find_first_of(" \n");
        check(n > 0 && n <= 64);
        const auto result = input.substr(0, n);
        ended = input[n] == '\n';
        input.remove_prefix(n + 1);
        return result;
    }

    void expect(Text label) noexcept { check(word() == label); }

    void end() noexcept {
        check(ended);
        ended = false;
    }

    bool empty() const noexcept { return input.empty(); }

    Text digest() noexcept {
        const auto key = word();
        check(key.size() == 64 && key.find_first_not_of("0123456789abcdef") == Text::npos);
        return key;
    }

    U number(U lo, U hi) noexcept {
        const auto value = word();
        check(value.size() == 1 || value.front() != '0');
        U result{};
        const auto last = value.data() + value.size();
        const auto [end, err] = std::from_chars(value.data(), last, result);
        check(err == std::errc{} && end == last && lo <= result && result <= hi);
        return result;
    }

    bool flag() noexcept { return number(0, 1) == 1; }
    void equals(U value) noexcept { (void)number(value, value); }
    void optional(bool present, U value) noexcept {
        if (present) equals(value);
        else expect("-");
    }
};

struct Generator {
    bool present{}, enabled{}, started{};
    U rating{}, delay{}, ramp{}, scale{1}, start{}, initial{}, fuel{}, prior{};

    void read(Reader& in) noexcept {
        in.expect("generator");
        const Text status = in.word();
        if (status != "-") {
            check(status == "0" || status == "1");
            present = true;
            enabled = status == "1";
            rating = in.number(1, watts);
            delay = in.number(0, 120);
            ramp = in.number(1, watts);
            const auto energy = in.number(0, 1'000'000'000);
            const auto startup = in.number(0, 1'000'000'000);
            scale = in.number(1, 1000) * 60;
            fuel = initial = energy * scale;
            start = startup * scale;
        }
        in.end();
    }

    U deliver(Reader& in, U minute, bool grid, bool permitted, U demand) noexcept {
        U output = 0;
        Text phase = !present ? "absent" : grid ? "standby" : "unavailable";
        if (enabled && !grid && permitted && demand > 0) {
            if (!started && fuel >= start) {
                fuel -= start;
                started = true;
            }
            if (!started || fuel < 1000) phase = "fuel-limit";
            else if (minute < delay) phase = "starting";
            else {
                phase = "generating";
                output = std::min({demand, fuel / 1000, prior + ramp, rating});
                fuel -= output * 1000;
            }
        }
        in.equals(output);
        in.expect(phase);
        in.optional(present, fuel);
        prior = output;
        return output;
    }
};

struct Storage {
    bool present{}, enabled{};
    U limit{}, energy{}, floor{}, scale{1};

    void read(Reader& in) noexcept {
        in.expect("ups");
        const auto status = in.word();
        if (status != "-") {
            check(status == "0" || status == "1");
            present = true;
            enabled = status == "1";
            limit = in.number(1, watts);
            const auto capacity = in.number(1, watts);
            const auto initial = in.number(0, capacity);
            const auto reserve = in.number(0, initial);
            scale = in.number(1, 1000) * 60'000;
            energy = initial * scale;
            floor = reserve * scale;
        }
        in.end();
    }

    U deliver(Reader& in, U gap, bool failed) noexcept {
        const U available = (energy - floor) / 1'000'000;
        const U output = enabled && !failed ? std::min({gap, available, limit}) : 0;
        energy -= output * 1'000'000;
        check(energy >= floor);
        in.equals(output);
        in.optional(present, energy);
        in.optional(present, (energy + scale / 2) / scale);
        return output;
    }
};

struct Load {
    Text id;
    U required{}, eligible{};
};

void check_loads(Reader& in, std::span<Load> loads, Text scenario, bool panel) noexcept {
    constexpr Text letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    constexpr Text ids = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
    std::pair<U,Text> prior{};
    bool has_cooling = false;
    std::size_t count = 0;
    for (auto& row : loads) {
        in.expect("load");
        row.id = in.word();
        check(row.id.size() <= 32 && letters.find(row.id.front()) != Text::npos &&
              row.id.find_first_not_of(ids) == Text::npos);
        for (const auto& other : loads.first(count)) check(row.id != other.id);
        const auto order = std::pair{in.number(1, max_loads), row.id};
        check(order > prior);
        prior = order;
        row.required = in.number(1, watts);
        const bool enabled = in.flag(), cooling = in.flag();
        has_cooling |= cooling;
        if (panel && enabled && !(cooling && scenario == "cooling-loss")) row.eligible = row.required;
        in.end();
        ++count;
    }
    check(has_cooling || scenario != "cooling-loss");
}

void verify(Reader& in) noexcept {
    in.expect("mog.panel-trace/v1");
    const Text basis = in.digest(), model = in.digest(), scenario = in.word();
    const bool outage = scenario == "grid-loss" || scenario == "start-failed" || scenario == "battery-loss";
    check(outage || scenario == "normal" || scenario == "panel-loss" || scenario == "cooling-loss");
    in.end();
    in.expect("panel");
    const U minutes = in.number(1, 120), grid_limit = in.number(1, watts);
    const bool grid = in.flag() && !outage;
    const bool transfer = in.flag(), panel = in.flag() && scenario != "panel-loss";
    const auto length = static_cast<std::size_t>(in.number(1, max_loads));
    const U demand = in.number(1, watts * max_loads);
    in.end();

    Generator gen;
    Storage ups;
    gen.read(in);
    ups.read(in);
    check(gen.present || scenario != "start-failed");
    check(ups.present || scenario != "battery-loss");
    std::array<Load, max_loads> buffer{};
    const auto loads = std::span{buffer}.first(length);
    check_loads(in, loads, scenario, panel);

    U total = 0, eligible = 0;
    for (const auto& row : loads) {
        total += row.required;
        eligible += row.eligible;
    }
    check(total == demand);
    U unserved = 0;
    for (U minute = 0; minute < minutes; ++minute) {
        in.expect("minute");
        in.equals(minute);
        const U purchased = grid && transfer ? std::min(grid_limit, eligible) : 0;
        in.equals(purchased);
        const bool allowed = transfer && panel && scenario != "start-failed";
        const U generated = gen.deliver(in, minute, grid, allowed, eligible);
        const U gap = eligible - (purchased + generated);
        const U supplied = purchased + generated + ups.deliver(in, gap, scenario == "battery-loss");
        check(supplied <= demand);
        in.equals(demand - supplied);

        U balance = supplied;
        for (const auto& row : loads) {
            const U credited = std::min(row.eligible, balance);
            balance -= credited;
            in.equals(row.required - credited);
        }
        check(balance == 0);
        unserved += demand - supplied;
        in.end();
    }
    in.expect("total");
    in.equals(unserved);
    in.equals((unserved + 30) / 60);
    in.optional(gen.present, (gen.initial - gen.fuel + gen.scale / 2) / gen.scale);
    in.end();
    check(in.empty());
    // The hex identifiers label the inputs. Their authenticity is outside this check.
    const int n = std::printf("{\"revision\":\"mog.panel-check/v1\",\"basis\":\"%.64s\","
                              "\"power_model_sha256\":\"%.64s\",\"verified_minutes\":%llu,"
                              "\"unserved_w_min\":%llu,\"authenticated\":false,"
                              "\"operational_authority\":false}\n", basis.data(), model.data(),
                              static_cast<unsigned long long>(minutes), static_cast<unsigned long long>(unserved));
    if (n < 0 || std::fflush(stdout) != 0) std::exit(3);
}
}  // namespace

int main(int argc, char**) {
    check(argc == 1);
    std::array<char, bytes + 1> buffer{};
    const auto size = std::fread(buffer.data(), 1, buffer.size(), stdin);
    check(size <= bytes && !std::ferror(stdin) && std::feof(stdin));
    Reader reader{Text(buffer.data(), size)};
    verify(reader);
}
