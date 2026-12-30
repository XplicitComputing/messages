//CPU self-test for common/sdf_tree.hpp
//
//Verifies:
//  1. FlatNode matches a GLSL uvec4 (16 bytes, 4-byte aligned)
//  2. post-order flattening: every child precedes its parent, root is last,
//     12 param floats per node, node count within MAX_NODES
//  3. the flat evaluator (mirroring fragment.glsl's sdf()) reproduces a
//     recursive reference evaluation of the tree at random points, for all
//     six demo shapes
//  4. shared subtrees (DAGs) are emitted once
//
//build: g++ -std=c++17 -I common sdf_tree_selftest.cpp -o sdf_tree_selftest && ./sdf_tree_selftest

#include "common/sdf_tree.hpp"

#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <random>
#include <vector>

//---- stub codes mirroring sdfops.h / element_types.h (values must match) ----
namespace SDF {
constexpr uint32_t NO_OP = 0u;
//unary operators
constexpr uint32_t INVERT = 130u, SHELL = 132u, THICKEN = 134u, THIN = 135u;
//binary operators
constexpr uint32_t UNION = 160u, SMOOTH_UNION = 161u, SUBTRACT = 162u,
                   SMOOTH_SUBTRACT = 163u, DIFFERENCE = 164u, SMOOTH_DIFFERENCE = 165u,
                   INTERSECT = 166u, SMOOTH_INTERSECT = 167u, XOR = 170u, MIX = 172u;
//primitive kinds (only those used by the demo shapes need real formulas)
constexpr uint32_t PLANE3 = 1u, SPHERE2 = 2u, GYROID2 = 3u, TORUS3 = 4u,
                   LIDINOID1 = 5u, SPHERE_CUT_HOLLOW4 = 6u, CYLINDER_ROUNDED3 = 7u,
                   FISCHER_KOCH2 = 8u, CYLINDER3 = 9u, TORUS_LINK4 = 10u;
}
using namespace SDF;

//---- float ports of the GPU formulas (sdfops.h / sdf3d.h) -------------------
struct V3 { float x, y, z; };
static inline float dot(V3 a, V3 b) { return a.x*b.x + a.y*b.y + a.z*b.z; }
static inline float len(V3 v) { return std::sqrt(dot(v, v)); }
static inline V3 sub(V3 a, V3 b) { return {a.x-b.x, a.y-b.y, a.z-b.z}; }
static inline V3 add(V3 a, V3 b) { return {a.x+b.x, a.y+b.y, a.z+b.z}; }
static inline V3 scl(V3 a, float s) { return {a.x*s, a.y*s, a.z*s}; }
static inline V3 abs3(V3 v) { return {std::fabs(v.x), std::fabs(v.y), std::fabs(v.z)}; }
static inline V3 max3(V3 a, V3 b) { return {std::max(a.x,b.x), std::max(a.y,b.y), std::max(a.z,b.z)}; }
static inline float clampf(float v, float lo, float hi) { return std::max(lo, std::min(v, hi)); }

//sdf3d: the primitives used by the demo shapes (params laid out as 4 x vec3)
static float sdf3d(uint32_t kind, V3 p, const float* P)
{
    auto v = [&](int i) { return V3{P[3*i], P[3*i+1], P[3*i+2]}; };
    switch (kind) {
        case PLANE3:            return dot(p, v(0)) + v(1).x; //plane(pos, n, h)
        case SPHERE2:           return len(p) - v(0).x;
        case GYROID2: {
            float a = v(0).x; V3 q{p.x/a, p.y/a, p.z/a};
            return a * (std::sin(q.x)*std::cos(q.y) + std::sin(q.y)*std::cos(q.z) + std::sin(q.z)*std::cos(q.x));
        }
        case TORUS3: {
            V3 q{len(V3{p.x, p.y, 0.f}) - v(0).x, p.z, 0.f}; //note: GPU torus uses (x,y) ring plane
            return len(q) - v(0).y;
        }
        case LIDINOID1: {
            float a = v(0).x; V3 q{p.x/a, p.y/a, p.z/a};
            return a * (std::sin(q.x)*std::cos(q.y) + std::sin(q.y)*std::cos(q.z)
                        + std::sin(q.z)*std::cos(q.x) + std::sin(q.x)*std::sin(q.y)*std::sin(q.z));
        }
        case SPHERE_CUT_HOLLOW4: {
            float r = v(0).x, h = v(0).y, t = v(0).z;
            float w = std::sqrt(r*r - h*h);
            V3 q{len(V3{p.x, p.z, 0.f}), p.y, 0.f};
            return ((h*q.x < w*q.y) ? len(sub(q, V3{w, h, 0.f})) : std::fabs(len(q) - r)) - t;
        }
        case CYLINDER_ROUNDED3: {
            float ra = v(0).x, rb = v(0).y, hh = v(0).z;
            V3 d{len(V3{p.x, p.z, 0.f}) - 2.f*ra + rb, std::fabs(p.y) - hh, 0.f};
            return std::min(std::max(d.x, d.y), 0.f) + len(max3(d, V3{0,0,0})) - rb;
        }
        case FISCHER_KOCH2: {
            float a = v(0).x; V3 q{p.x/a, p.y/a, p.z/a};
            return a * (std::sin(2*q.x)*std::cos(q.y)*std::cos(q.z)
                        + std::sin(2*q.y)*std::cos(q.z)*std::cos(q.x)
                        + std::sin(2*q.z)*std::cos(q.x)*std::cos(q.y));
        }
        case CYLINDER3: {
            V3 a = v(0), b = v(1); float r = v(2).x;
            V3 ba = sub(b, a), pa = sub(p, a);
            float baba = dot(ba, ba), paba = dot(pa, ba);
            float x = len(sub(scl(pa, baba), scl(ba, paba))) - r*baba;
            float y = std::fabs(paba - baba*0.5f) - baba*0.5f;
            float x2 = x*x, y2 = y*y*baba;
            float d = (std::max(x, y) < 0.f) ? -std::min(x2, y2)
                                             : (((x > 0.f) ? x2 : 0.f) + ((y > 0.f) ? y2 : 0.f));
            return std::copysign(std::sqrt(std::fabs(d)), d) / baba;
        }
        case TORUS_LINK4: {
            float le = v(0).x, r1 = v(0).y, r2 = v(0).z;
            V3 q{p.x, std::max(std::fabs(p.y) - le, 0.f), p.z};
            return len(V3{len(V3{q.x, q.y, 0.f}) - r1, q.z, 0.f}) - r2;
        }
        default: return 0.f; //unused kinds in the demo shapes
    }
}

//sdfops.h operators
static float unary_operator(uint32_t op, float s, float k)
{
    switch (op) {
        case INVERT:   return -s;
        case SHELL:    return std::fabs(s) - k;
        case THICKEN:  return s - k;
        case THIN:     return s + k;
        default:       return s;
    }
}
static float binary_operator(uint32_t op, float a, float b, float k)
{
    switch (op) {
        case UNION:         return std::min(a, b);
        case SMOOTH_UNION:  { k = std::max(k, 1e-2f); return -std::log(std::exp(-a/k) + std::exp(-b/k)) * k; }
        case DIFFERENCE:    return std::max(a, -b);
        case INTERSECT:     return std::max(a, b);
        case XOR:           return std::max(std::min(a, b), -std::max(a, b));
        case MIX:           return k*a + (1.f-k)*b;
        default:            return a;
    }
}

//---- evaluators ---------------------------------------------------------------
//recursive reference over the CPU tree (ground truth)
static float eval_recursive(const std::vector<Node>& nodes, int i, V3 p)
{
    const Node& n = nodes[i];
    if (n.op < FIRST_UNARY_OP) return sdf3d(n.op, p, n.params.data());
    if (n.op < FIRST_BINARY_OP) return unary_operator(n.op, eval_recursive(nodes, n.left, p), n.k);
    return binary_operator(n.op, eval_recursive(nodes, n.left, p), eval_recursive(nodes, n.right, p), n.k);
}

//flat evaluator: mirrors fragment.glsl's sdf() exactly
static float eval_flat(const FlatProgram& prog, V3 p)
{
    if (prog.nodes.empty()) return 1e30f;
    std::vector<float> results(prog.nodes.size());
    for (size_t i = 0; i < prog.nodes.size(); ++i) {
        const FlatNode& n = prog.nodes[i]; //k is a float here; the GPU reads it via uintBitsToFloat
        if (n.op < FIRST_UNARY_OP)
            results[i] = sdf3d(n.op, p, prog.params.data() + 12*i);
        else if (n.op < FIRST_BINARY_OP)
            results[i] = unary_operator(n.op, results[n.left], n.k);
        else
            results[i] = binary_operator(n.op, results[n.left], results[n.right], n.k);
    }
    return results.back();
}

//---- invariants ---------------------------------------------------------------
static void check_flat(const FlatProgram& prog, const std::vector<Node>& tree, int root, int maxNodes)
{
    assert(!prog.nodes.empty());
    assert(prog.nodes.size() <= (size_t)maxNodes);
    assert(prog.params.size() == 12 * prog.nodes.size());
    for (size_t i = 0; i < prog.nodes.size(); ++i) {
        const FlatNode& n = prog.nodes[i];
        if (n.op >= FIRST_UNARY_OP) //internal node: children must precede it
            assert(n.left < i);
        if (n.op >= FIRST_BINARY_OP)
            assert(n.right < i);
    }
    //root is last, and its op matches the tree root's op
    assert(prog.nodes.back().op == tree[root].op);
}

//---- demo shapes: mirror switch_shape() in gpu_implicit_render_test_3d.cpp ----
static void build_shape(int variation, SDFTree& scene)
{
    scene.clear();
    switch (variation) {
        case 0: //ball
        {
            int sphere = scene.addPrimitive(SPHERE2, .4f);
            int lidinoid = scene.addPrimitive(LIDINOID1, .04f);
            scene.setRoot(scene.addUnary(THIN, scene.addBinary(DIFFERENCE, sphere, lidinoid), .03f));
            break;
        }
        case 1: //basket
        {
            int bowl = scene.addPrimitive(SPHERE_CUT_HOLLOW4, .4f, -.05f, .02f);
            int gyroid = scene.addPrimitive(GYROID2, .01f);
            int torus = scene.addPrimitive(TORUS3, .4f, .03f, .02f);
            scene.setRoot(scene.addBinary(SMOOTH_UNION, scene.addBinary(INTERSECT, bowl, gyroid), torus, .02f));
            break;
        }
        case 2: //trivet (hot plate)
        {
            int plate = scene.addPrimitive(PLANE3, 0.f, 1.f, 0.f, -.05f);
            int ball = scene.addPrimitive(SPHERE2, .4f);
            int lidinoid = scene.addPrimitive(LIDINOID1, .04f);
            scene.setRoot(scene.addBinary(INTERSECT,
                                          scene.addBinary(INTERSECT, scene.addUnary(SHELL, plate), ball),
                                          scene.addUnary(SHELL, lidinoid)));
            break;
        }
        case 3: //swiss cheese
        {
            int body = scene.addPrimitive(CYLINDER_ROUNDED3, .25f, .2f, .01f);
            int holes = scene.addPrimitive(FISCHER_KOCH2, .02f);
            int rind = scene.addPrimitive(CYLINDER_ROUNDED3, .25f, .2f, .01f);
            int cutX = scene.addPrimitive(CYLINDER3, 0.f, .1f, 0.f, 0.f, 1.f, 0.f, 1.f);
            int cutY = scene.addPrimitive(CYLINDER3, .1f, 0.f, 0.f, 1.f, 0.f, 0.f, 1.f);
            int cutZ = scene.addPrimitive(CYLINDER3, 0.f, 0.f, .1f, 0.f, 0.f, 1.f, 1.f);
            int d = scene.addBinary(INTERSECT, body, scene.addUnary(THICKEN, holes, .01f));
            d = scene.addBinary(UNION, d, scene.addUnary(SHELL, rind, .01f));
            d = scene.addBinary(INTERSECT, d, scene.addUnary(INVERT, cutX));
            d = scene.addBinary(INTERSECT, d, scene.addUnary(INVERT, cutY));
            d = scene.addBinary(INTERSECT, d, scene.addUnary(INVERT, cutZ));
            scene.setRoot(d);
            break;
        }
        case 4: //chain link
        {
            int link = scene.addPrimitive(TORUS_LINK4, .2f, .2f, .05f, .1f);
            int lidinoid = scene.addPrimitive(LIDINOID1, .01f);
            scene.setRoot(scene.addBinary(INTERSECT, link, lidinoid));
            break;
        }
        case 5: //time-varying morphing
        {
            int sphereA = scene.addPrimitive(SPHERE2, .5f);
            int gyroid = scene.addPrimitive(GYROID2, .02f, .1f);
            int sphereB = scene.addPrimitive(SPHERE2, .2f);
            scene.setRoot(scene.addBinary(MIX, scene.addUnary(THIN, scene.addBinary(INTERSECT, sphereA, gyroid), .05f), sphereB, .25f));
            break;
        }
    }
}

int main()
{
    static_assert(sizeof(FlatNode) == 16 && alignof(FlatNode) == 4, "FlatNode must match a GLSL uvec4");

    std::mt19937 rng(42);
    std::uniform_real_distribution<float> coord(-0.8f, 0.8f);

    for (int shape = 0; shape < 6; ++shape) {
        SDFTree scene;
        build_shape(shape, scene);
        FlatProgram prog = scene.flatten();
        check_flat(prog, scene.nodes(), scene.root(), scene.maxNodes());

        float worst = 0.f;
        for (int s = 0; s < 2000; ++s) {
            V3 p{coord(rng), coord(rng), coord(rng)};
            float a = eval_recursive(scene.nodes(), scene.root(), p);
            float b = eval_flat(prog, p);
            if (std::fabs(a - b) > worst) worst = std::fabs(a - b);
        }
        std::printf("shape %d: %2zu nodes, flat==recursive (worst |diff| = %.3e)\n", shape, prog.nodes.size(), worst);
        assert(worst < 1e-6f);
    }

    //DAG: a shared subtree must be emitted once
    {
        SDFTree t;
        int leaf = t.addPrimitive(SPHERE2, .3f);
        int u1 = t.addUnary(THIN, leaf, .01f);
        int u2 = t.addUnary(SHELL, leaf, .02f);
        t.setRoot(t.addBinary(UNION, u1, u2));
        FlatProgram p = t.flatten();
        assert(p.nodes.size() == 4); //leaf, thin, shell, union - leaf emitted once
        std::printf("dag:   %zu nodes (shared subtree emitted once)\n", p.nodes.size());
    }

    //error paths
    {
        SDFTree t;
        bool threw = false;
        try { t.flatten(); } catch (const std::runtime_error&) { threw = true; }
        assert(threw); //flatten with no root throws

        t.setMaxNodes(4); //small explicit capacity -> fast, deterministic limit check
        for (int i = 0; i < t.maxNodes(); ++i) t.addPrimitive(SPHERE2, .3f);
        threw = false;
        try { t.addPrimitive(SPHERE2, .3f); } catch (const std::runtime_error&) { threw = true; }
        assert(threw); //node limit enforced at assembly time
    }

    std::printf("all sdf_tree self-tests passed\n");
    return 0;
}
