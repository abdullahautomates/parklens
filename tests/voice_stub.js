// Browser-only test doubles, injected solely by tests/run_browser_qa.py.
const realFetch=window.fetch.bind(window);
window.__voiceTest={fail:false,deny:false,played:0,stopped:0,answer:null};
window.fetch=async(url,options)=>{
 if(url==='/api/voice/status')return new Response(JSON.stringify({enabled:true,agent_configured:true}),{status:200});
 if(url==='/api/voice/agent-session')return new Response(JSON.stringify({signed_url:'wss://api.elevenlabs.io/v1/convai/conversation?token=test-only',dynamic_variables:{welcome:'Hey, heading to Thad Cochran Center?'}}));
 if(url==='/api/voice/agent-tool')return realFetch('/_agent_tool',options);
 if(url==='/api/voice/request'){
  if(window.__voiceTest.fail)return new Response(JSON.stringify({error:'ElevenLabs could not be reached. Check internet access or use a destination button.'}),{status:502});
  const transcript=window.__voiceTest.answer==='yes'?'Yes':window.__voiceTest.answer==='no'?'No':(window.__voiceTest.transcript || 'Parking near Cook Library');
  const context=JSON.parse(options.body.get('voice_context') || '{}');
  window.__voiceTest.lastContext=context;
  return realFetch('/_interpret',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({transcript,context,mode:options.body.get('mode'),permit:options.body.get('permit')})});
 }
 if(url==='/api/voice/command'){
  const payload=JSON.parse(options.body);
  window.__voiceTest.lastContext=payload.voice_context;
  window.__voiceTest.commands=(window.__voiceTest.commands || []).concat(payload.transcript);
  return realFetch('/_interpret',{...options,body:JSON.stringify(payload)});
 }
 if(url==='/api/voice/speak')return new Response(JSON.stringify({reply:'For Cook Library, try Greene Lot.',audio:btoa('mock-mp3')}));
 return realFetch(url,options);
};
Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>{
 if(window.__voiceTest.deny)throw new DOMException('Denied','NotAllowedError');
 return{getTracks:()=>[{stop:()=>window.__voiceTest.stopped++}]};
}}});
window.MediaRecorder=class extends EventTarget{
 static isTypeSupported(){return true;}
 constructor(){super();this.state='inactive';this.mimeType='audio/webm';}
 start(){this.state='recording';}
 stop(){this.state='inactive';queueMicrotask(()=>{const event=new Event('dataavailable');event.data=new Blob(['test-recording']);this.dispatchEvent(event);this.dispatchEvent(new Event('stop'));});}
};
window.Audio=class{play(){window.__voiceTest.played++;setTimeout(()=>this.onended?.(),30);return Promise.resolve();}pause(){} };
window.__agentTest={started:0,ended:0,muted:[],updates:[]};
window.ElevenLabsClient={Conversation:{startSession:async options=>{
 const test=window.__agentTest;test.options=options;test.started++;
 const session={endSession:async()=>{test.ended++;},setMicMuted:value=>test.muted.push(value),sendContextualUpdate:text=>test.updates.push(text)};
 test.session=session;
 setTimeout(()=>{options.onMessage({source:'ai',message:'Hey, heading to Thad Cochran Center?'});options.onModeChange({mode:'listening'});},20);
 return session;
}}};
