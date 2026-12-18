/*
 * model_census.cpp -- C++ cross-check for xc-modelqa (XC-Messages bindings).
 *
 * Loads a *.xcs file through the generated C++ accessors and prints the same
 * census that `xc-modelqa.py info` reports, so the python and C++ bindings
 * can be verified against each other on identical bytes.
 *
 * Build with ./build.sh (see below); links libxcmessages.a when present,
 * otherwise compiles the generated pb sources directly.
 */
#include <functional>
#include <fstream>
#include <iostream>
#include <set>
#include <string>

#include "concept.pb.h"

namespace {

int g_vec = 0;
int g_ann = 0;
std::set<std::string> g_names;

void count_vector(const Messages::Vector64& v) {
    ++g_vec;
    if (!v.units().empty()) ++g_ann;
    if (!v.name().empty()) g_names.insert(v.name());
}

void walk_model(const Messages::Model& m) {
    for (const auto& v : m.default_data().data()) count_vector(v);
    for (const auto& sub : m.sub_models()) walk_model(sub);
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: model_census <file.xcs>\n";
        return 2;
    }
    std::ifstream in(argv[1], std::ios::binary);
    if (!in) {
        std::cerr << "cannot open " << argv[1] << "\n";
        return 2;
    }
    Messages::System sys;
    if (!sys.ParseFromIstream(&in)) {  // note: protobuf C++ spells it 'Istream'
        std::cerr << "parse failed: not a serialized Messages::System\n";
        return 2;
    }

    const auto& m = sys.meta();
    std::cout << "system   : " << (m.name().empty() ? std::string("(unnamed)") : m.name()) << "\n";
    std::cout << "scripts  : " << sys.script_size() << "\n";
    int n_cmd = 0, n_vars = 0;
    for (const auto& sc : sys.script()) {
        n_cmd += sc.sequence_size();
        const auto& v = sc.variables();
        n_vars += v.int_names_size() + v.bool_names_size()
                + v.double_names_size() + v.string_names_size();
    }
    std::cout << "models   : " << sys.models_size() << "\n";
    std::cout << "commands : " << n_cmd << "\n";
    std::cout << "variables: " << n_vars << "\n";

    for (const auto& sc : sys.script())
        for (const auto& cmd : sc.sequence()) {
            for (const auto& v : cmd.function().data()) count_vector(v);
            for (const auto& v : cmd.data().data()) count_vector(v);
        }
    for (const auto& mo : sys.models()) walk_model(mo);
    for (const auto& v : sys.physical_constants().data()) count_vector(v);
    for (const auto& vis : m.media())
        for (const auto& v32 : vis.extras()) {
            ++g_vec;
            if (!v32.units().empty()) ++g_ann;
            if (!v32.name().empty()) g_names.insert(v32.name());
        }
    std::cout << "vectors  : " << g_vec << " (annotated=" << g_ann
              << " distinct names=" << g_names.size() << ")\n";
    std::cout << "couplings: " << sys.couplings_size() << "\n";
    return 0;
}