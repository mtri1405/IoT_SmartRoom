#include "../../common/link.h"
#include <WebServer.h>
#include <Wire.h>
#include <DHT20.h>
#include <LiquidCrystal_I2C.h>
#include <WiFi.h>

WebServer web(80);
DHT20 dht;
LiquidCrystal_I2C lcd(settings::lcdAddress,16,2);
bool lamp, fan, pump, dhtOk, busReady, lcdReady;
float temperature, humidity;

uint32_t sequence, lastSample;
char bootId[9], apPassword[17];
struct Cached {
  String id, method, params;
  JsonDocument ack;
  uint32_t time;
};
Cached cache[32];

enum class Output { Lamp, Fan, Pump };

bool setOutput(Output target, bool value) {
  bool *state = &lamp;
  int pin = settings::lampLed;
  if (target == Output::Fan) { state = &fan; pin = settings::fanOut; }
  if (target == Output::Pump) { state = &pump; pin = settings::pumpOut; }
  bool changed = *state != value;
  digitalWrite(pin, value ? HIGH : LOW);
  *state = value;
  return changed;
}

void displayState() {
  if (!lcdReady) return;
  char first[32], second[32];
  if (dhtOk) snprintf(first,sizeof first,"T:%.1fC H:%.0f%%",temperature,humidity);
  else snprintf(first,sizeof first,"T:--.-C H:--%%");
  snprintf(second,sizeof second,"Quat:%d Bom:%d D:%d", fan,pump,lamp);
  // Fixed width prevents stale characters when OFF becomes ON.
  for (int row=0; row<2; ++row) {
    char padded[17];
    snprintf(padded,sizeof padded,"%-16.16s",row ? second : first);
    lcd.setCursor(0,row);
    lcd.print(padded);
  }
}

void sample() {
  lastSample=millis();
  dhtOk=busReady && dht.read()==DHT20_OK;
  if (dhtOk) {
    temperature=dht.getTemperature();
    humidity=dht.getHumidity();
    dhtOk=isfinite(temperature) && isfinite(humidity) && humidity>=0 && humidity<=100;
  }

}

void snapshot(JsonDocument &doc) {
  linkio::header(doc,"telemetry");
  doc["boot_id"]=bootId;
  doc["seq"]=sequence;
  doc["uptime_ms"]=millis();
  doc["temperature"]=nullptr;
  doc["humidity"]=nullptr;
  if (dhtOk) {
    doc["temperature"]=roundf(temperature*10)/10.0;
    doc["humidity"]=roundf(humidity*10)/10.0;
  }
  if (!dhtOk) doc["sensor_error"]="dht20";
  doc["pump"]=pump;
  doc["lamp"]=lamp;
  doc["fan"]=fan;
}
void publish() {
  displayState();
  ++sequence;
  JsonDocument doc;
  snapshot(doc);
  linkio::send(doc);
}

const char *apply(const JsonDocument &rpc, bool &changed) {
  if (rpc["method"]!="setActuator") return "unsupported_method";
  JsonVariantConst params=rpc["params"];
  Output target;
  if (params["target"]=="lamp") target=Output::Lamp;
  else if (params["target"]=="fan") target=Output::Fan;
  else if (params["target"]=="pump") target=Output::Pump;
  else return "invalid_params";
  if (!params["value"].is<bool>()) return "invalid_params";
  changed=setOutput(target,params["value"].as<bool>());
  return nullptr;
}

void reply(const String &id, const char *error, JsonDocument &ack) {
  linkio::header(ack,"ack");
  ack["request_id"]=id;
  ack["status"]=error ? "error" : "ok";
  if (error) ack["error"]=error;
  else {
    ack["state"]["lamp"]=lamp;
    ack["state"]["fan"]=fan;
    ack["state"]["pump"]=pump;
  }
}

void handleRadio(const linkio::Frame &frame) {
  JsonDocument rpc;
  if (!linkio::parse(frame,rpc) || rpc["type"]!="rpc" || !rpc["request_id"].is<const char*>()) return;
  String id=rpc["request_id"].as<String>();
  if (!id.length()) return;
  String method, params;
  serializeJson(rpc["method"],method);
  // Canonicalize valid params so reversing object keys is still a retry.
  JsonVariantConst p=rpc["params"];
  if (p.is<JsonObjectConst>() && p.size()==2 && p["target"].is<const char*>() && p["value"].is<bool>()) {
    JsonDocument ordered;
    ordered["target"]=p["target"];
    ordered["value"]=p["value"];
    serializeJson(ordered,params);
  } else serializeJson(p,params);
  uint32_t now=millis();
  Cached *slot=nullptr;
  JsonDocument ack;
  for (auto &entry : cache) {
    if (!entry.id.length() || now-entry.time>=60000) { slot=&entry; continue; }
    if (entry.id!=id) continue;
    if (entry.method==method && entry.params==params) linkio::send(entry.ack);
    else { reply(id,"request_id_conflict",ack); linkio::send(ack); }
    return;
  }
  bool changed=false;
  const char *error=slot ? apply(rpc,changed) : "device_busy";
  reply(id,error,ack);
  if (slot) {
    slot->id=id;
    slot->method=method;
    slot->params=params;
    slot->time=now;
    slot->ack=ack;
  }
  linkio::send(ack);
  if (changed) publish();
}

const char page[] PROGMEM=R"PAGE(<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Smart Room</title>
<h1>Smart Room</h1><p id="data">Đang đọc cảm biến…</p><div id="controls"></div><p id="message"></p>
<script>
const data=document.querySelector('#data'),message=document.querySelector('#message');
async function refresh(){try{const r=await fetch('/state',{cache:'no-store'});const s=await r.json();
data.textContent='Nhiệt độ: '+(s.temperature??'—')+' °C | Độ ẩm: '+(s.humidity??'—')+' % | Bơm: '+(s.pump?'bật':'tắt')+' | Đèn: '+(s.lamp?'bật':'tắt')+' | Quạt: '+(s.fan?'bật':'tắt')+(s.sensor_error?' | '+s.sensor_error:'');}
catch{data.textContent='Mất kết nối với YoloUNO';}}
for(const [target,label] of [['lamp','đèn'],['fan','quạt'],['pump','bơm']]) for(const value of [true,false]){
const b=document.createElement('button'); b.textContent=(value?'Bật ':'Tắt ')+label;
b.onclick=async()=>{try{const r=await fetch('/actuator',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({target,value})});message.textContent=r.ok?'Đã áp dụng':'Lệnh bị từ chối';}catch{message.textContent='Không nhận được phản hồi';}await refresh();};
document.querySelector('#controls').append(b);}
refresh();setInterval(refresh,2000);
</script></html>)PAGE";

struct Button {
  int pin;
  Output target;
  bool raw = HIGH, stable = HIGH;
  uint32_t since = 0;

  void poll() {
    bool level = digitalRead(pin);
    if (level != raw) { raw=level; since=millis(); }
    if (raw == stable || millis()-since < 35) return;
    stable=raw;
    if (stable == LOW) {
      setOutput(target,target == Output::Fan ? !fan : !pump);
      publish();
    }
  }
};
Button fanKey{settings::fanButton,Output::Fan};
Button pumpKey{settings::pumpButton,Output::Pump};

void setup() {
  Serial.begin(115200);
  pinMode(settings::lampLed,OUTPUT);
  pinMode(settings::fanOut,OUTPUT);
  pinMode(settings::pumpOut,OUTPUT);
  setOutput(Output::Lamp,false);
  setOutput(Output::Fan,false);
  setOutput(Output::Pump,false);
  pinMode(settings::fanButton,INPUT_PULLUP);
  pinMode(settings::pumpButton,INPUT_PULLUP);
  busReady=Wire.begin(settings::sda,settings::scl);
  if (busReady) {
    dht.begin();
    Wire.beginTransmission(settings::lcdAddress);
    lcdReady=Wire.endTransmission()==0;
    if (lcdReady) { lcd.begin(); lcd.backlight(); }
  }
  WiFi.mode(WIFI_AP_STA);
  snprintf(bootId,sizeof bootId,"%08lx",(unsigned long)esp_random());
  snprintf(apPassword,sizeof apPassword,"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());
  bool apReady=WiFi.softAP("SmartRoom-YoloUNO",apPassword,settings::channel);
  bool radioReady=linkio::begin(settings::bridgeMac);
  web.on("/",HTTP_GET,[]{ web.send_P(200,"text/html; charset=utf-8",page); });
  web.on("/state",HTTP_GET,[]{
    JsonDocument doc;
    snapshot(doc);
    String body;
    serializeJson(doc,body);
    web.send(200,"application/json",body);
  });
  web.on("/actuator",HTTP_POST,[]{
    JsonDocument rpc, params;
    String body=web.arg("plain");
    if (body.length()>240 || deserializeJson(params,body)) { web.send(400,"text/plain","invalid_params"); return; }
    rpc["method"]="setActuator";
    rpc["params"]=params;
    bool changed=false;
    const char *error=apply(rpc,changed);
    web.send(error ? 400 : 200,"text/plain",error ? error : "ok");
    if (changed) publish();
  });
  web.begin();
  delay(150);
  Serial.printf("STA MAC %s | ESP-NOW %s | AP %s\n",WiFi.macAddress().c_str(),radioReady?"ready":"unconfigured",apReady?"ready":"failed");
  sample();
  publish();
}
void loop() {
  // USB CDC may attach after setup: request connection details at any time.
  if (Serial.available()) {
    while (Serial.available()) Serial.read();
    Serial.printf("STA %s | SmartRoom-YoloUNO | password %s | http://%s/\n",
        WiFi.macAddress().c_str(),apPassword,WiFi.softAPIP().toString().c_str());
  }
  fanKey.poll();
  pumpKey.poll();
  web.handleClient();
  linkio::Frame frame;
  if (linkio::take(frame)) handleRadio(frame);
  if (millis()-lastSample>=5000) { sample(); publish(); }
  delay(1);
}
