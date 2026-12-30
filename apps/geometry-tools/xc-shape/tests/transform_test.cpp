//CPU test for transform operators (TRANSLATE 136 / ROTATE 137 / SCALE 138 /
//TRANSFORM 139) in common/sdfops.h, sdf_tree.hpp and sdf_text.hpp.
//
//A recursive reference evaluator mirrors the shader's top-down semantics:
//position flows down through transforms, distance flows up with the
//conservative min|s_i| correction for scale. Only sphere + transforms +
//union are needed to pin the math; the six demo shapes cover the rest.
#include "common/sdf_tree.hpp"
#include "common/sdf_text.hpp"
#include <cmath>
#include <cstdio>
using namespace SDF;

static int fails = 0;
#define CHECK(c, m) do{ if(!(c)){ printf("FAIL: %s\n", m); ++fails; } else { printf("ok:   %s\n", m);} }while(0)

struct V3 { float x, y, z; };
static V3 sub(V3 a, V3 b){ return {a.x-b.x, a.y-b.y, a.z-b.z}; }
static float len(V3 v){ return std::sqrt(v.x*v.x + v.y*v.y + v.z*v.z); }

//recursive reference: evaluate tree node i at world point p (top-down)
static float evalNode(const SDFTree& t, int i, V3 p)
{
    const Node& n = t.nodes()[i];
    auto P = [&](int slot){ return V3{n.params[3*slot], n.params[3*slot+1], n.params[3*slot+2]}; };
    switch (n.op) {
        case 60u: //SPHERE2: sphere(p, p0.x)
            return len(p) - P(0).x;
        case 136u: //TRANSLATE
            return evalNode(t, n.left, sub(p, P(0)));
        case 137u: { //ROTATE: axis=p0 (unit), angle=params[3], pivot=params[4..6]
            V3 a = P(0); float ang = n.params[3]; V3 piv{n.params[4], n.params[5], n.params[6]};
            V3 v = sub(p, piv);
            float c = std::cos(ang), s = std::sin(ang);
            // R(-ang) * v (Rodrigues)
            V3 cr{a.y*v.z - a.z*v.y, a.z*v.x - a.x*v.z, a.x*v.y - a.y*v.x};
            float d = a.x*v.x + a.y*v.y + a.z*v.z;
            V3 q{v.x*c - cr.x*s + a.x*d*(1.f-c), v.y*c - cr.y*s + a.y*d*(1.f-c), v.z*c - cr.z*s + a.z*d*(1.f-c)};
            return evalNode(t, n.left, {q.x+piv.x, q.y+piv.y, q.z+piv.z});
        }
        case 138u: { //SCALE: conservative min|s_i| correction
            V3 s = P(0);
            float corr = std::min(std::min(std::fabs(s.x), std::fabs(s.y)), std::fabs(s.z));
            return evalNode(t, n.left, {p.x/s.x, p.y/s.y, p.z/s.z}) * corr;
        }
        case 160u: //UNION
            return std::min(evalNode(t, n.left, p), evalNode(t, n.right, p));
        default:
            return 0.f; //unused kinds in this test
    }
}

static bool near(float a, float b, float eps = 1e-5f){ return std::fabs(a-b) <= eps; }

int main(){
    //--- translate(sphere): analytic |p - t| - r -----------------------------
    {
        SDFTree t;
        int s = t.addPrimitive(60u, 0.4f);
        std::array<float,12> p{}; p[0]=0.3f; p[1]=-0.2f; p[2]=0.1f;
        t.setRoot(t.addTransform(136u, s, p));
        CHECK(near(evalNode(t, t.root(), {0.3f,-0.2f,0.1f}), -0.4f), "translate: centre distance = -r");
        CHECK(near(evalNode(t, t.root(), {0.7f,-0.2f,0.1f}), 0.f), "translate: surface point = 0");
        CHECK(near(evalNode(t, t.root(), {0.f,0.f,0.f}), len(V3{0.3f,-0.2f,0.1f}) - 0.4f), "translate: origin distance analytic");
    }
    //--- rotate(translate(sphere)) about z by +90 deg -------------------------
    {
        SDFTree t;
        int s = t.addPrimitive(60u, 0.25f);
        std::array<float,12> tr{}; tr[0]=0.5f; //sphere centre at (0.5,0,0) in child space
        int moved = t.addTransform(136u, s, tr);
        std::array<float,12> rot{}; rot[2]=1.f; rot[3]=1.57079633f; //axis z, +90 deg, pivot origin
        t.setRoot(t.addTransform(137u, moved, rot));
        // world point (0, 0.5, 0) is the rotated centre: R(+90) maps (0.5,0)->(0,0.5)
        CHECK(near(evalNode(t, t.root(), {0.f,0.5f,0.f}), -0.25f), "rotate: rotated centre distance = -r");
        CHECK(near(evalNode(t, t.root(), {0.f,0.75f,0.f}), 0.f), "rotate: rotated surface point = 0");
    }
    //--- scale non-uniform: axis surface points exact, correction conservative ---
    {
        SDFTree t;
        int s = t.addPrimitive(60u, 0.3f);
        std::array<float,12> sc{}; sc[0]=1.f; sc[1]=2.f; sc[2]=1.f;
        t.setRoot(t.addTransform(138u, s, sc));
        CHECK(near(evalNode(t, t.root(), {0.3f,0.f,0.f}), 0.f), "scale: x-axis surface point = 0");
        CHECK(near(evalNode(t, t.root(), {0.f,0.6f,0.f}), 0.f), "scale: y-axis surface point = 0 (stretched)");
        // uniform scale is exact everywhere
        SDFTree u;
        int us = u.addPrimitive(60u, 0.3f);
        std::array<float,12> usc{}; usc[0]=usc[1]=usc[2]=2.f;
        u.setRoot(u.addTransform(138u, us, usc));
        CHECK(near(evalNode(u, u.root(), {0.6f,0.f,0.f}), 0.f), "uniform scale: surface point = 0");
        CHECK(near(evalNode(u, u.root(), {1.2f,0.f,0.f}), 0.6f), "uniform scale: distance doubled exactly");
    }
    //--- validation -----------------------------------------------------------
    {
        SDFTree t; int s = t.addPrimitive(60u, 0.3f);
        std::array<float,12> bad{}; bad[0]=1.f; bad[1]=0.f; bad[2]=1.f;
        bool threw = false; try { t.addTransform(138u, s, bad); } catch(...) { threw = true; }
        CHECK(threw, "addTransform rejects zero scale component");
        std::array<float,12> zeroAxis{};
        threw = false; try { t.addTransform(137u, s, zeroAxis); } catch(...) { threw = true; }
        CHECK(threw, "addTransform rejects zero rotate axis");
        threw = false; try { t.addUnary(136u, s); } catch(...) { threw = true; }
        CHECK(threw, "addUnary rejects transform codes (use addTransform)");
    }
    //--- .dx3 parsing ----------------------------------------------------------
    {
        SceneFile sf = parseScene("ball = sphere 0.25\nroot = translate 0.5 -0.2 0.1 ball\n");
        CHECK(sf.ok, ".dx3: translate parses");
        if (sf.ok) CHECK(sf.program.nodes.size() == 2, ".dx3: translate program has 2 nodes");
        sf = parseScene("root = rotate 0 0 1 0.785398 0 0 0 (scale 1 2 1 (sphere 0.3))\n");
        CHECK(sf.ok, ".dx3: nested rotate/scale parses");
        if (sf.ok) CHECK(sf.program.nodes.size() == 3, ".dx3: nested program has 3 nodes");
        sf = parseScene("root = scale 1 0 1 (sphere 0.3)\n");
        CHECK(!sf.ok, ".dx3: zero scale rejected with error");
        sf = parseScene("root = rotate 0 0 0 1.0 0 0 0 (sphere 0.3)\n");
        CHECK(!sf.ok, ".dx3: zero rotate axis rejected with error");
        sf = parseScene("root = translate 0.5 0.5 (sphere 0.3)\n");
        CHECK(!sf.ok, ".dx3: wrong transform arity rejected with error");
    }
    printf("\n%s (%d failures)\n", fails? "TESTS FAILED":"ALL PASS", fails);
    return fails ? 1 : 0;
}
