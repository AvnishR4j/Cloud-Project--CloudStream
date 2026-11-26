// Deadline surge through the real API: 100 students sign in, get an upload URL and post a PDF to S3
// within about one minute. Needs k6 (https://k6.io) and accounts from scripts/seed_demo.py.
//
//   k6 run scripts/loadtest.k6.js \
//     -e API=https://xxxx.execute-api.ap-south-1.amazonaws.com -e REGION=ap-south-1 \
//     -e CLIENT_ID=<UserPoolClientId> -e ASSIGNMENT=<assignmentId> \
//     -e EMAILS=aarav.04@example.com,ananya.05@example.com -e PASSWORD=Student123
//
// Each virtual user signs in as one of EMAILS (round-robin) and uploads docs/demo-pdfs/01_good_answer.pdf.
import http from 'k6/http'
import { check, sleep } from 'k6'
import { Trend } from 'k6/metrics'

const pdf = open('../docs/demo-pdfs/01_good_answer.pdf', 'b')
const uploadUrlTime = new Trend('upload_url_ms', true)
const s3Time = new Trend('s3_post_ms', true)

export const options = {
  scenarios: {
    deadline_surge: { executor: 'ramping-arrival-rate', startRate: 5, timeUnit: '1s', preAllocatedVUs: 100,
      stages: [{ target: 30, duration: '20s' }, { target: 30, duration: '30s' }, { target: 0, duration: '10s' }] },
  },
  thresholds: { http_req_failed: ['rate<0.01'], upload_url_ms: ['p(95)<800'] },
}

export function setup() {
  const emails = __ENV.EMAILS.split(',')
  const tokens = emails.map((email) => {
    const res = http.post(
      `https://cognito-idp.${__ENV.REGION}.amazonaws.com/`,
      JSON.stringify({ AuthFlow: 'USER_PASSWORD_AUTH', ClientId: __ENV.CLIENT_ID, AuthParameters: { USERNAME: email, PASSWORD: __ENV.PASSWORD } }),
      { headers: { 'Content-Type': 'application/x-amz-json-1.1', 'X-Amz-Target': 'AWSCognitoIdentityProviderService.InitiateAuth' } },
    )
    return res.json('AuthenticationResult.IdToken')
  })
  return { tokens }
}

export default function (data) {
  const token = data.tokens[__ITER % data.tokens.length]
  const r = http.post(`${__ENV.API}/assignments/${__ENV.ASSIGNMENT}/upload-url`, '{}', {
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  })
  uploadUrlTime.add(r.timings.duration)
  if (!check(r, { 'upload url issued': (x) => x.status === 200 })) return
  const ticket = r.json('data')
  const form = Object.assign({}, ticket.fields, { file: http.file(pdf, 'answer.pdf', 'application/pdf') })
  const up = http.post(ticket.url, form)
  s3Time.add(up.timings.duration)
  check(up, { 'stored in S3': (x) => x.status === 204 || x.status === 201 || x.status === 200 })
  sleep(0.1)
}
