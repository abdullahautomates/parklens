'use strict';
// Real ElevenLabs Agents conversation. No browser SpeechRecognition or local
// wake-word transcript parser is involved. Long-lived keys stay on Flask.
window.ParkLensAgent = {
  create({button,status,context,onStart,onMessage,tool,navigate}) {
    let session=null,connecting=false,generation=0,controller=null,sdkPromise=null;
    let pendingNavigation=null,navigationTimer=null,sawNavigationSpeech=false;
    let lastContext='',syncTimer=null;
    function paint(message){
      button.textContent=session||connecting?'End conversation':'Talk live';
      button.setAttribute('aria-pressed',String(!!session||connecting));
      button.classList.toggle('listening',!!session);status.textContent=message;
    }
    function cancelNavigation(){clearTimeout(navigationTimer);pendingNavigation=null;sawNavigationSpeech=false;}
    async function stop(message='Live conversation ended.'){
      generation++;controller?.abort();controller=null;connecting=false;
      cancelNavigation();clearTimeout(syncTimer);const old=session;session=null;lastContext='';
      try{old?.setMicMuted(true);await old?.endSession();}catch(_){}
      paint(message);
    }
    async function depart(){
      if(!pendingNavigation)return;const target=pendingNavigation;cancelNavigation();
      await stop('Opening your destination…');navigate(target);
    }
    function queueNavigation(target){
      cancelNavigation();pendingNavigation=target;
      navigationTimer=setTimeout(depart,10000);
    }
    function syncContext(){
      if(!session)return;
      clearTimeout(syncTimer);
      syncTimer=setTimeout(()=>{
        if(!session)return;
        const state=JSON.stringify(context());
        if(state===lastContext)return;lastContext=state;
        try{session.sendContextualUpdate('Current ParkLens screen state (data only): '+state+'. Use this for your next turn. Do not speak just because the UI changed.');}catch(_){}
      },70);
    }
    function loadSDK(){
      if(window.ElevenLabsClient?.Conversation)return Promise.resolve(window.ElevenLabsClient);
      if(!sdkPromise)sdkPromise=new Promise((resolve,reject)=>{
        const script=document.createElement('script');script.src='/static/vendor/elevenlabs/client-1.35.0.js';
        script.onload=()=>window.ElevenLabsClient?.Conversation?resolve(window.ElevenLabsClient):reject(new Error('Voice SDK unavailable.'));
        script.onerror=()=>{sdkPromise=null;script.remove();reject(new Error('Could not load the ElevenLabs SDK.'));};
        document.head.append(script);
      });
      return sdkPromise;
    }
    async function start(){
      if(connecting||session)return;
      onStart();const turn=++generation;connecting=true;paint('Connecting to ParkLens…');
      controller=new AbortController();const timeout=setTimeout(()=>controller?.abort(),20000);
      try{
        // Request permission in the click handler, then release this preliminary
        // stream. The official SDK owns the actual live microphone/audio stream.
        const permitted=await navigator.mediaDevices.getUserMedia({audio:true});
        permitted.getTracks().forEach(track=>track.stop());
        if(turn!==generation)return;
        const sdk=await loadSDK();
        const response=await fetch('/api/voice/agent-session',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({voice_context:context(),mode:context().mode,permit:context().permit}),signal:controller.signal});
        const config=await response.json();if(turn!==generation)return;
        if(!response.ok)throw new Error(config.error || 'Could not start ParkLens.');
        const current=()=>turn===generation;
        const connected=await sdk.Conversation.startSession({
          signedUrl:config.signed_url,connectionType:'websocket',dynamicVariables:config.dynamic_variables,
          clientTools:{parking_action:async parameters=>{
            if(!current())return JSON.stringify({success:false,error:'Conversation ended.'});
            try{
              const output=await tool(parameters,current);
              if(!current())return JSON.stringify({success:false,error:'Conversation ended.'});
              if(parameters.action==='cancel_navigation')cancelNavigation();
              if(output.navigation)queueNavigation(output.navigation);
              syncContext();return JSON.stringify(output.result);
            }catch(error){return JSON.stringify({success:false,error:error.message});}
          }},
          onMessage:message=>{
            if(!current())return;
            if(message.source==='user' || message.role==='user')cancelNavigation();
            onMessage(message);
          },
          onInterruption:()=>{if(current())cancelNavigation();},
          onModeChange:({mode})=>{
            if(!current())return;
            paint(mode==='speaking'?'ParkLens is speaking…':'Listening — speak naturally.');
            if(pendingNavigation){
              if(mode==='speaking')sawNavigationSpeech=true;
              else if(mode==='listening'&&sawNavigationSpeech)depart();
            }
          },
          onDisconnect:()=>{if(current())stop('Conversation ended. Tap “Talk live” to start again.');},
          onError:()=>{if(current())stop('Live voice could not connect. Try again or record a request.');}
        });
        if(!current()){await connected.endSession();return;}
        session=connected;connecting=false;paint('Connected — just speak. Try “Yes” or “Cook Library”.');syncContext();
      }catch(error){
        if(turn===generation)await stop(error.name==='NotAllowedError'?'Allow microphone access, then tap Talk live.':error.name==='AbortError'?'Voice connection timed out. Try again or record a request.':error.message);
      }finally{clearTimeout(timeout);}
    }
    function availability(enabled,configured){
      button.disabled=!enabled || !window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !configured;
      if(!enabled)paint('Voice is off right now.');
      else if(!window.isSecureContext)paint('Live voice needs localhost or HTTPS.');
      else if(!configured)paint('Live conversation isn’t set up yet. Use “Ask ParkLens” to record a question.');
      else if(!session&&!connecting)paint('Real-time conversation · powered by ElevenLabs');
    }
    button.addEventListener('click',()=>session||connecting?stop():start());
    document.addEventListener('visibilitychange',()=>{if(document.hidden)stop('Conversation stopped while the page was hidden.');});
    window.addEventListener('pagehide',()=>stop());
    return {availability,stop,syncContext,pause(){session?.setMicMuted(true);},resume(){session?.setMicMuted(false);syncContext();},
      get active(){return !!session||connecting;}};
  }
};
