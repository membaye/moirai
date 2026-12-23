// Runs many cases per process. stdin: binary records, see tools/lockstep.py.
#include "Vmoirai_core.h"
#include "Vmoirai_core___024root.h"
#include "verilated.h"
#include <cstdio>
#include <vector>
#include <cstdint>
static uint32_t rd(){uint32_t v; if(fread(&v,4,1,stdin)!=1) exit(0); return v;}
int main(int argc,char**argv){
  Vmoirai_core d; 
  for(;;){
    uint32_t cyc=rd(), lat=rd(), od=rd(), nsp=rd();
    std::vector<uint32_t> prog(512); for(auto&x:prog) x=rd();
    std::vector<uint32_t> sp(nsp); for(auto&x:sp) x=rd();
    std::vector<uint8_t> tx[4]; size_t tp[4]={0,0,0,0};
    for(int c=0;c<4;c++){uint32_t n=rd(); for(uint32_t i=0;i<n;i++) tx[c].push_back(rd());}
    std::vector<uint32_t> pin(cyc); for(auto&x:pin) x=rd();
    d.rst_n=0; d.clk=0; d.spawn_req=0; d.kill_all=0; d.rx_full=0; d.imem_q=0; d.pin_i=0; d.eval(); d.rst_n=1;
    d.cfg_lat=lat; d.cfg_od=od; size_t k=0; uint32_t q=0; int over=-1; 
    std::vector<uint32_t> out; std::vector<uint32_t> ev;
    for(uint32_t c=0;c<cyc;c++){
      d.imem_q=q; d.pin_i=pin[c];
      d.spawn_req = k<nsp && c>=8; if(k<nsp){d.spawn_pc=sp[k]&511; d.spawn_frame=sp[k]>>9;}
      uint32_t ne=0,td=0; for(int i=0;i<4;i++) if(tp[i]<tx[i].size()){ne|=1<<i; td|=(uint32_t)tx[i][tp[i]]<<(8*i);} 
      d.tx_ne=ne; d.tx_data=td; d.eval();
      auto*r=d.rootp; uint32_t now=d.now; 
      if(r->moirai_core__DOT__xv){
        uint32_t lag=(now - r->moirai_core__DOT__xt)&0xffff;
        if(over<0 && lag>=lat) over=((now-lag)&0xffff)+lat;
        if((r->moirai_core__DOT__ir>>28)==6 && !r->moirai_core__DOT__any_free) ev.push_back(4u<<28), ev.push_back(r->moirai_core__DOT__xt);
        uint32_t iq=r->moirai_core__DOT__ir; if((iq>>28)==14) ev.push_back(3u<<28|(iq&15)), ev.push_back(r->moirai_core__DOT__xt);
        if(d.rx_push) ev.push_back(1u<<28|__builtin_ctz(d.rx_push)<<8|d.rx_data), ev.push_back(r->moirai_core__DOT__xt);
      }
      if(d.spawn_ack){ev.push_back(2u<<28|sp[k]); ev.push_back(now);}
      bool ack=d.spawn_ack; uint32_t en=d.imem_en, ad=d.imem_addr, pp=d.tx_pop;
      d.clk=1; d.eval(); if(en) q=prog[ad]; if(ack) k++;
      for(int i=0;i<4;i++) if(pp>>i&1) tp[i]++;
      if(d.ev_late){ev.push_back(5u<<28); ev.push_back(now);} if(d.ev_ovf){ev.push_back(6u<<28); ev.push_back(now);}
      d.clk=0; d.eval(); out.push_back(d.pin_oe<<16|d.pin_o);
    }
    uint32_t h[2]={(uint32_t)over,(uint32_t)(ev.size()/2)}; fwrite(h,4,2,stdout);
    fwrite(ev.data(),4,ev.size(),stdout); fwrite(out.data(),4,out.size(),stdout);
    for(int i=0;i<32;i++){uint32_t v=d.rootp->moirai_core__DOT__rf[i]; fwrite(&v,4,1,stdout);} fflush(stdout);
  }
}
