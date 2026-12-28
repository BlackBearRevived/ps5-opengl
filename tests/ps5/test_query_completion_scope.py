#!/usr/bin/env python3
"""Actual query completion helper: target-only waits and nonblocking polling."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[2];s=(root/'src/gallium/ps5/ps5_screen.c').read_text()
a=s.index('static bool\nps5_draw_batch_query_ready(');b=s.index('#ifdef PS5_GPU_TIMER_QUERIES\nstatic void\nps5_detach_timer(',a)
for name in ['ps5_get_timestamp','ps5_begin_query','ps5_end_query',
             'ps5_destroy_query','ps5_render_condition']:
 i=s.index('\n'+name+'(');f=s[i:s.index('\n}\n',i)]
 assert 'ps5_draw_batch_drain();' not in f, name
 if name == 'ps5_render_condition':
  assert 'ps5_draw_batch_drain_query' not in f
  assert 'ps5_draw_batch_query_ready(query, wait)' in f
 elif name == 'ps5_destroy_query':
  assert 'ps5_draw_batch_drain_query(query);' in f
 else:
  screen = 'screen' if name == 'ps5_get_timestamp' else 'base->screen'
  assert f'ps5_screen_submit_lock({screen});' in f
  assert f'ps5_screen_submit_unlock({screen});' in f
for name in ['ps5_get_query_result','ps5_get_query_result_resource']:
 i=s.index('\n'+name+'(');f=s[i:s.index('\n}\n',i)]
 assert 'ps5_draw_batch_drain();' not in f
 assert 'ps5_draw_batch_query_ready(query,' in f
start=s.index('static void\nps5_render_condition(')
end=s.index('static bool\nps5_prepare_occlusion_query(', start)
clear=s.index('\nps5_clear(')
assert 'ps5_draw_batch_drain_query' not in s[clear:s.index('\n}\n',clear)]
code=r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#define PS5_INFLIGHT_BATCH_CAPACITY 3
enum pipe_render_cond_flag { PIPE_RENDER_COND_WAIT, PIPE_RENDER_COND_NO_WAIT,
                             PIPE_RENDER_COND_BY_REGION_WAIT, PIPE_RENDER_COND_BY_REGION_NO_WAIT };
enum { PIPE_QUERY_OCCLUSION_COUNTER, PIPE_QUERY_OCCLUSION_PREDICATE,
       PIPE_QUERY_OCCLUSION_PREDICATE_CONSERVATIVE, PIPE_QUERY_SO_OVERFLOW_PREDICATE,
       PIPE_QUERY_SO_OVERFLOW_ANY_PREDICATE };
struct pipe_context { int unused; };
struct pipe_query;
struct ps5_query { unsigned value, type; bool ready; };
struct ps5_context { struct pipe_context base; struct ps5_query *render_condition_query;
                     bool render_condition_skip; };
struct ps5_deferred_batch { uint64_t sequence; unsigned count; struct { struct ps5_query *occlusion_query; } slots[4]; };
static struct ps5_deferred_batch ps5_deferred,ps5_inflight[3];
static unsigned ps5_inflight_head,ps5_inflight_count,waits,polls,submits,locked;
static uint64_t ps5_completed_sequence,next_sequence;
static bool available;
static int ps5_deferred_mutex;
static void simple_mtx_lock(int *m){(void)m;assert(!locked);locked=1;}
static void simple_mtx_unlock(int *m){(void)m;assert(locked);locked=0;}
static bool ps5_draw_batch_retire_one_locked(bool wait) {
 assert(locked);if(wait)waits++;else polls++;
 if(!ps5_inflight_count||(!wait&&!available))return false;
 struct ps5_deferred_batch *b=&ps5_inflight[ps5_inflight_head];
 for(unsigned i=0;i<b->count;i++)if(b->slots[i].occlusion_query)b->slots[i].occlusion_query->value++;
 ps5_completed_sequence=b->sequence;memset(b,0,sizeof(*b));ps5_inflight_head=(ps5_inflight_head+1)%3;ps5_inflight_count--;return true;
}
static void ps5_draw_batch_retire_locked(bool wait){while(ps5_inflight_count&&ps5_draw_batch_retire_one_locked(wait)){} }
static void ps5_draw_batch_flush_locked(void){
 assert(locked);if(ps5_inflight_count==3)assert(ps5_draw_batch_retire_one_locked(true));
 ps5_deferred.sequence=++next_sequence;ps5_inflight[(ps5_inflight_head+ps5_inflight_count++)%3]=ps5_deferred;
 memset(&ps5_deferred,0,sizeof(ps5_deferred));submits++;
}
static void enqueue(struct ps5_query *q){ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=q;simple_mtx_lock(&ps5_deferred_mutex);ps5_draw_batch_flush_locked();simple_mtx_unlock(&ps5_deferred_mutex);}
"""+s[a:b]+s[start:end]+r"""
int main(void){
 struct ps5_query q={0},other={0},empty={0};
 enqueue(&q);enqueue(&other);
 ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=&other;
 assert(!ps5_draw_batch_query_ready(&q,false)&&waits==0&&polls==1&&q.value==0);
 assert(ps5_draw_batch_query_ready(&q,true)&&waits==1&&q.value==1&&other.value==0&&ps5_inflight_count==1&&ps5_deferred.count==1);
 unsigned n=submits;assert(ps5_draw_batch_query_ready(&q,true)&&waits==1&&submits==n);
 ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=&other;
 assert(ps5_draw_batch_query_ready(&empty,false)&&ps5_deferred.count==1&&submits==n);
 enqueue(&other);enqueue(&other);assert(ps5_inflight_count==3);
 ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=&q;n=submits;
 assert(!ps5_draw_batch_query_ready(&q,false)&&submits==n&&ps5_deferred.count==1&&waits==1);
 available=true;assert(ps5_draw_batch_query_ready(&q,false)&&waits==1&&q.value==2&&ps5_inflight_count==0);
 available=false;enqueue(&q);enqueue(&other);
 ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=&other;enqueue(&q);
 assert(ps5_draw_batch_query_ready(&q,true)&&q.value==4&&ps5_inflight_count==0);
 struct ps5_context c={0};
 for(int mode=0;mode<4;mode++)for(unsigned invert=0;invert<2;invert++) {
  struct ps5_query target={.ready=true};
  unsigned before=waits;
  enqueue(&target);enqueue(&other);
  ps5_render_condition(&c.base,(struct pipe_query*)&target,invert,mode);
  if(mode==PIPE_RENDER_COND_NO_WAIT||mode==PIPE_RENDER_COND_BY_REGION_NO_WAIT) {
   assert(waits==before&&ps5_inflight_count==2);
   assert(ps5_render_condition_passes(&c));
   assert(ps5_draw_batch_query_ready(&target,true));
   assert(ps5_render_condition_passes(&c)); /* same decision across the scope */
  } else {
   assert(ps5_render_condition_passes(&c)==!invert);
  }
  assert(waits==before+1&&ps5_inflight_count==1&&target.value==1);
  for(unsigned v=0;v<=1;v++) {
   target.value=v;
   ps5_render_condition(&c.base,(struct pipe_query*)&target,invert,mode);
   assert(ps5_render_condition_passes(&c)==(v!=invert));
   assert(waits==before+1&&ps5_inflight_count==1);
  }
  ps5_render_condition(&c.base,NULL,false,mode);
  assert(ps5_render_condition_passes(&c));
  assert(ps5_draw_batch_query_ready(&other,true));
 }
 /* A full queue and deferred target must not force a wait or submission. */
 for(int i=0;i<3;i++)enqueue(&other);
 q.ready=true;
 ps5_deferred.count=1;ps5_deferred.slots[0].occlusion_query=&q;
 unsigned before=waits;n=submits;
 ps5_render_condition(&c.base,(struct pipe_query*)&q,true,PIPE_RENDER_COND_NO_WAIT);
 assert(ps5_render_condition_passes(&c)&&waits==before&&n==submits&&ps5_deferred.count==1);
 assert(!locked);return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'test.c';p.write_text(code)
 subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
print('Query-only completion, no-wait availability, full FIFO, wraparound and result collection PASS')
