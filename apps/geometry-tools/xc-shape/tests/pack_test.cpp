#include "common/sdf_tree.hpp"
#include <cstdio>
#include <cstring>
#include <cstdint>
using namespace SDF;
static int fails = 0;
#define CHECK(c, m) do{ if(!(c)){ printf("FAIL: %s\n", m); ++fails; } else { printf("ok:   %s\n", m);} }while(0)

int main(){
    SDFTree t;
    int a = t.addPrimitive(1, 0.5f, 0.1f, 0.2f);
    int b = t.addPrimitive(7, 0.f, 0.f, 0.f, 1.f, 2.f, 3.f);
    t.setRoot(t.addBinary(160, a, b, 0.25f));
    FlatProgram prog = t.flatten();
    CHECK(prog.nodes.size()==3, "flatten -> 3 nodes");
    CHECK(prog.params.size()==36, "params -> 36 floats (12/node)");

    const size_t M = 8;
    std::vector<char> blk = prog.pack(M);
    CHECK(blk.size() == 80*M, "block size == 80*MAX_NODES");
    auto u32 = [&](size_t off){ uint32_t v; std::memcpy(&v, blk.data()+off, 4); return v; };
    auto f32 = [&](size_t off){ float v; std::memcpy(&v, blk.data()+off, 4); return v; };
    CHECK(u32(0)==1u, "node0.op @ offset 0");
    CHECK(u32(16)==7u, "node1.op @ offset 16");
    CHECK(u32(32)==160u, "node2(UNION).op @ offset 32");
    CHECK(u32(32+4)==0u && u32(32+8)==1u, "node2 left=0 right=1");
    size_t P = 16*M;
    CHECK(f32(P+0)==0.5f && f32(P+4)==0.1f && f32(P+8)==0.2f, "node0 p0 vec3 @ 16M (stride16)");
    // node1 params are flat idx 12..23 -> vec3 slots 4..7 -> offsets P+64,P+80,P+96,P+112
    CHECK(f32(P+64)==0.f && f32(P+64+4)==0.f, "node1 p0 vec3 @ 16M+64");
    CHECK(f32(P+80)==1.f && f32(P+80+4)==2.f && f32(P+80+8)==3.f, "node1 p1 vec3 @ 16M+80");
    CHECK((uint8_t)blk[P+12]==0 && (uint8_t)blk[P+15]==0, "vec3 pad bytes zero");

    SDFTree s; s.setMaxNodes(2);
    s.addPrimitive(1); s.addPrimitive(1);
    bool threw=false; try { s.addPrimitive(1); } catch(...){ threw=true; }
    CHECK(threw, "append throws at maxNodes=2");
    s.clear(); s.setMaxNodes(1000);
    int cur = s.addPrimitive(1);
    for(int i=0;i<300;i++){ int leaf=s.addPrimitive(1); cur=s.addBinary(160, cur, leaf); }
    s.setRoot(cur);
    FlatProgram big = s.flatten();   // 1 + 300*(leaf+binary) = 601 nodes; would throw at default 204
    CHECK(big.nodes.size()==601, "connected 300-leaf chain -> 601 nodes (raised limit honored)");

    printf("\n%s (%d failures)\n", fails? "TESTS FAILED":"ALL PASS", fails);
    return fails?1:0;
}
