// ledger_crosscheck -- read a .xcs written by the Python side and verify it independently.
//
// The point is language parity, not duplication: if xc-deepbarron's conservation claim survives a
// round trip through libxcmessages in another language, then the schema really is carrying it rather
// than one module's private conventions. Checks performed here use only what the schema states:
//
//   * every Vector64 declares components and carries exactly that many values;
//   * size_hint is present as [1, components] -- the only reliable FP64 discriminator a consumer has;
//   * units are declared, because an undeclared quantity cannot be audited for dimension;
//   * each conservation Rule (op 2 ==) matches the sum of its vector to within rounding.
//
// Exit codes follow house semantics: 0 Complete, anything else Error.

#include <cmath>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

#include "concept.pb.h"
#include "vector.pb.h"

namespace {

int failures = 0;

void check(bool ok, const std::string& what) {
    if (ok) {
        std::cout << "PASS " << what << "\n";
    } else {
        std::cout << "FAIL " << what << "\n";
        ++failures;
    }
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: ledger_crosscheck <system.xcs>\n";
        return 1;
    }

    std::ifstream in(argv[1], std::ios::binary);
    if (!in) {
        std::cerr << "error: cannot open " << argv[1] << "\n";
        return 1;
    }

    Messages::System system;
    if (!system.ParseFromIstream(&in)) {
        std::cerr << "error: " << argv[1] << " is not a parseable System\n";
        return 1;
    }

    check(system.has_physical_constants(), "System carries physical_constants");
    const Messages::Record64& record = system.physical_constants();
    check(record.data_size() > 0, "ledger declares at least one quantity");

    for (const auto& vector : record.data()) {
        const std::string label = vector.name().empty() ? "<unnamed>" : vector.name();
        check(vector.components() > 0, label + ": components declared");
        check(static_cast<int>(vector.values_size()) ==
                  static_cast<int>(vector.components()),
              label + ": value count matches components");
        check(vector.size_hint_size() == 2 && vector.size_hint(0) == 1 &&
                  static_cast<int>(vector.size_hint(1)) ==
                      static_cast<int>(vector.components()),
              label + ": size_hint is [1, components]");
        check(!vector.units().empty(), label + ": units declared");
    }

    // conservation: a rule stating pk == value must agree with the vector that carries pk
    for (const auto& rule : record.requirements()) {
        if (rule.op() != 2) {  // comparator range is 1..8; 2 is equality by this app's mapping
            continue;
        }
        const Messages::Vector64* found = nullptr;
        for (const auto& vector : record.data()) {
            if (vector.name() == rule.pk()) {
                found = &vector;
                break;
            }
        }
        if (found == nullptr) {
            check(false, "rule on '" + rule.pk() + "' has no matching vector");
            continue;
        }
        double total = 0.0;
        for (const double value : found->values()) {
            total += value;
        }
        const bool agrees = std::fabs(total - rule.value()) <= 1e-9 * (1.0 + std::fabs(rule.value()));
        check(agrees, "rule '" + rule.pk() + " == ' matches the ledger sum ("
                          + std::to_string(total) + " vs " + std::to_string(rule.value()) + ")");
    }

    // note grammar: lock/unlock/terminal records and collateral mints must keep the
    // field order ledger_from_system() replays, or a re-read cannot reconstruct history.
    for (const auto& note : system.notes()) {
        const bool is_record = note.rfind("lock|", 0) == 0 || note.rfind("unlock|", 0) == 0 ||
                               note.rfind("terminal|", 0) == 0 || note.rfind("event|", 0) == 0 ||
                               note.rfind("draw|", 0) == 0;  // sampled Markov transitions
        if (!is_record) continue;
        int pipes = 0;
        for (char c : note) if (c == '|') ++pipes;
        check(pipes == 6 || pipes == 7, "note grammar: '" + note.substr(0, 24) +
              "...' has 7 or 8 fields");
    }

    if (failures != 0) {
        std::cout << failures << " check(s) failed\n";
        return 1;
    }
    std::cout << "ledger_crosscheck: all checks passed\n";
    return 0;
}