//CPU test for the .txt/.dx3 scene-description interpreter (common/sdf_text.hpp).
//No GL dependency: verifies that text parses into the same expression trees as the
//hard-coded switch_shape() demos, that named bindings resolve/reuse, and that bad input
//is rejected with a clear error.
#include "common/sdf_text.hpp"

#include <cmath>
#include <cstdio>
#include <string>

using namespace SDF;

static int g_fail = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("FAIL(line %d): %s\n", __LINE__, #cond); ++g_fail; } } while (0)

//count nodes of a given op code in an assembled tree
static int countOp(const SDFTree& t, uint32_t op) {
    int c = 0;
    for (const Node& n : t.nodes()) if (n.op == op) ++c;
    return c;
}

int main() {
    //--- the six built-in composite shapes, reproduced in .dx3 text -------------
    //ball (4 nodes)
    {
        SceneFile r = parseScene(
            "ball   = sphere 0.4\n"
            "bump   = lidinoid 0.04\n"
            "root   = thin 0.03 (difference ball bump)\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 4);
        CHECK(r.tree.root() >= 0 && r.tree.nodes()[r.tree.root()].op == THIN);
    }
    //basket (5 nodes)
    {
        SceneFile r = parseScene(
            "bowl   = sphere_cut_hollow 0.4 -0.05 0.02\n"
            "web    = gyroid 0.01\n"
            "rim    = torus 0.4 0.03 0.02\n"
            "root   = smooth_union 0.02 (intersect bowl web) rim\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 5);
        CHECK(r.tree.nodes()[r.tree.root()].op == SMOOTH_UNION);
        const Node& bowl = r.tree.nodes()[0];   //first primitive added
        CHECK(bowl.op == SPHERE_CUT_HOLLOW4);
        CHECK(std::fabs(bowl.params[0] - 0.4f) < 1e-6f);
        CHECK(std::fabs(bowl.params[1] + 0.05f) < 1e-6f);
        CHECK(std::fabs(bowl.params[2] - 0.02f) < 1e-6f);
    }
    //trivet (7 nodes)
    {
        SceneFile r = parseScene(
            "plate  = plane 0 1 0 -0.05\n"
            "dome   = sphere 0.4\n"
            "bump   = lidinoid 0.04\n"
            "root   = intersect (intersect (shell plate) dome) (shell bump)\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 7);
    }
    //swiss cheese (16 nodes; 'd' is re-bound sequentially)
    {
        SceneFile r = parseScene(
            "body   = cylinder_rounded 0.25 0.2 0.01\n"
            "holes  = fischer_koch 0.02\n"
            "rind   = cylinder_rounded 0.25 0.2 0.01\n"
            "cutX   = cylinder 0 0.1 0 0 1 0 1\n"
            "cutY   = cylinder 0.1 0 0 1 0 0 1\n"
            "cutZ   = cylinder 0 0 0.1 0 0 1 1\n"
            "d      = intersect body (thicken 0.01 holes)\n"
            "d      = union d (shell rind)\n"
            "d      = intersect d (invert cutX)\n"
            "d      = intersect d (invert cutY)\n"
            "root   = intersect d (invert cutZ)\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 16);
        CHECK(r.tree.nodes()[r.tree.root()].op == INTERSECT);
    }
    //chain link (3 nodes)
    {
        SceneFile r = parseScene(
            "link   = torus_link 0.2 0.2 0.05 0.1\n"
            "bump   = lidinoid 0.01\n"
            "root   = intersect link bump\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 3);
    }
    //morph (6 nodes)
    {
        SceneFile r = parseScene(
            "blobA  = sphere 0.5\n"
            "web    = gyroid 0.02 0.1\n"
            "blobB  = sphere 0.2\n"
            "root   = mix 0.25 (thin 0.05 (intersect blobA web)) blobB\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 6);
        const Node& g = r.tree.nodes()[1];   //gyroid is the second primitive added
        CHECK(g.op == GYROID2);
        CHECK(std::fabs(g.params[0] - 0.02f) < 1e-6f);
        CHECK(std::fabs(g.params[1] - 0.1f) < 1e-6f);
    }

    //--- a bare expression (no bindings) becomes the root -----------------------
    {
        SceneFile r = parseScene(
            "smooth_union 0.02 (intersect (sphere 0.4) (gyroid 0.01)) (torus 0.4 0.03 0.02)\n");
        CHECK(r.ok);
        CHECK(r.program.nodes.size() == 5);
    }

    //--- named binding reuse: one sphere + one gyroid shared by two intersects --
    {
        SceneFile r = parseScene(
            "s = sphere 0.4\n"
            "g = gyroid 0.01\n"
            "x = intersect s g\n"
            "y = intersect s g\n"
            "root = union x y\n");
        CHECK(r.ok);
        CHECK(countOp(r.tree, SPHERE2) == 1);    //s defined once
        CHECK(countOp(r.tree, GYROID2) == 1);    //g defined once
        CHECK(countOp(r.tree, INTERSECT) == 2);  //x and y both reference s,g
        CHECK(r.program.nodes.size() == 5);
    }

    //--- error cases: each must be rejected -------------------------------------
    {
        SceneFile r = parseScene("root = frobnicate 0.1\n");                       CHECK(!r.ok); //unknown symbol
        SceneFile r2 = parseScene("root = intersect a b\n");                       CHECK(!r2.ok); //undefined reference
        SceneFile r3 = parseScene("a = sphere 0.4\nroot = union a\n");             CHECK(!r3.ok); //missing child
        SceneFile r4 = parseScene("a = sphere .4\nb = torus .3 .1 .05\nc = sphere .2\nroot = union a b c\n"); CHECK(!r4.ok); //trailing tokens
        SceneFile r5 = parseScene("union = sphere 0.4\n");                         CHECK(!r5.ok); //reserved keyword bound
        SceneFile r6 = parseScene("# only comments\n\n");                          CHECK(!r6.ok); //no root
        SceneFile r7 = parseScene("root = smooth_union 1 2 (sphere .4) (torus .3 .1 .05)\n"); CHECK(!r7.ok); //2 scalar params on a binary op
    }

    //--- node budget is enforced during assembly ---------------------------------
    {
        std::string s = "n0 = sphere 0.4\n";
        for (int i = 1; i <= 50; ++i) s += "n" + std::to_string(i) + " = union n" + std::to_string(i - 1) + " (sphere 0.4)\n";
        s += "root = n50\n";
        SceneFile r = parseScene(s, 10);   //budget of 10 << the ~101 nodes this chain needs
        CHECK(!r.ok);
    }

    //--- full keyword coverage: every primitive/operator parses to its code -----
    {
        for (const auto& kv : keywords()) {
            const std::string& name = kv.first;
            std::string src;
            if (kv.second.kind == KwKind::Primitive)  src = "root = " + name + " 0.3 0.2 0.1\n";
            else if (kv.second.kind == KwKind::Unary && kv.second.nFixedParams >= 0) {
                //transform operators: fixed vector parameters (valid values per op)
                static const std::map<std::string, std::string> tf = {
                    {"translate", "0.1 0.2 0.3"}, {"rotate", "0 0 1 0.5 0 0 0"},
                    {"scale", "1 2 1"}, {"transform", "0 0 0 0 0 0 1 1 1 1"}};
                src = "a = sphere 0.4\nroot = " + name + " " + tf.at(name) + " a\n";
            }
            else if (kv.second.kind == KwKind::Unary) src = "a = sphere 0.4\nroot = " + name + " a\n";
            else                                      src = "a = sphere 0.4\nb = sphere 0.3\nroot = " + name + " a b\n";
            SceneFile r = parseScene(src);
            CHECK(r.ok);
            if (r.ok) CHECK(r.tree.nodes()[r.tree.root()].op == kv.second.code); //emits the declared code
        }
    }
    //--- spot-check exact codes against element_types.h / sdfops.h --------------
    {
        auto primCode = [](const char* kw){ SceneFile r = parseScene(std::string("root = ")+kw+" 0.3 0.2 0.1\n"); return r.ok ? r.tree.nodes()[r.tree.root()].op : 0u; };
        auto binCode  = [](const char* kw){ SceneFile r = parseScene(std::string("a = sphere 0.4\nb = sphere 0.3\nroot = ")+kw+" a b\n"); return r.ok ? r.tree.nodes()[r.tree.root()].op : 0u; };
        CHECK(primCode("sphere")        == 60u);   // SPHERE2
        CHECK(primCode("torus_link")    == 97u);   // TORUS_LINK4
        CHECK(primCode("gyroid")        == 100u);  // GYROID2
        CHECK(primCode("lidinoid")      == 102u);  // LIDINOID1
        CHECK(primCode("fischer_koch")  == 105u);  // FISCHER_KOCH2
        CHECK(binCode("smooth_subtract")== 163u);  // SMOOTH_SUBTRACT
        CHECK(binCode("smooth_difference")==165u); // SMOOTH_DIFFERENCE
        CHECK(binCode("smooth_intersect")== 167u); // SMOOTH_INTERSECT
    }

    if (g_fail == 0) std::printf("ALL sdf_text tests passed\n");
    else std::printf("%d sdf_text test(s) FAILED\n", g_fail);
    return g_fail ? 1 : 0;
}