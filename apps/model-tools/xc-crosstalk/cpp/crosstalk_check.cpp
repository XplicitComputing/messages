// crosstalk_check -- C++ cross-check for xc-crosstalk.
//
// Reads a binary .xcs (concept.proto System) and prints the coupling census:
// one line per declared Coupling. The Python gate resolves zones against
// topologies; this tool independently confirms, from the compiled bindings,
// that the same couplings are present with the same modes -- a second
// implementation of the read path, so a binding drift shows up as a diff.
//
// Build:  ./build.sh            (protoc + g++, links libprotobuf)
// Run:    ./crosstalk_check <System.xcs>
#include <fstream>
#include <iostream>
#include <string>

#include "concept.pb.h"

namespace xc = ::Messages;   // package Messages in the *.proto files

static const char* mode_name(uint32_t v) {
    switch (v) {
        case 0: return "default";
        case 1: return "1:1";
        case 2: return "nearest";
        case 3: return "distance";
        case 4: return "least-square";
        case 5: return "projected";
        case 6: return "view-factor";
        case 7: return "immersed";
        case 8: return "contact (docs only)";
        default: return "unknown";
    }
}

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: crosstalk_check <System.xcs>\n";
        return 2;
    }
    std::ifstream in(argv[1], std::ios::binary);
    if (!in) {
        std::cerr << "cannot open " << argv[1] << "\n";
        return 1;
    }
    xc::System system;
    if (!system.ParseFromIstream(&in)) {
        std::cerr << "failed to parse " << argv[1] << " as concept.proto System\n";
        return 1;
    }
    std::cout << "system: " << system.meta().name() << " couplings: "
              << system.couplings_size() << "\n";
    for (const auto& c : system.couplings()) {
        std::cout << "  " << c.name() << " | " << c.source_system() << "#"
                  << c.source_region().id() << " -> " << c.target_system() << "#"
                  << c.target_region().id() << " | mode=" << mode_name(c.sampling_mode())
                  << " (" << c.sampling_mode() << ") | enabled=" << std::boolalpha
                  << c.enabled() << " | dofs=" << c.dofs_size() << "\n";
    }
    return 0;
}
