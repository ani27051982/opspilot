// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import java.io.IOException;
import java.time.Duration;
import java.util.Optional;
import org.springframework.http.HttpRequest;
import org.springframework.http.client.ClientHttpRequestExecution;
import org.springframework.http.client.ClientHttpRequestInterceptor;
import org.springframework.http.client.ClientHttpResponse;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.http.converter.FormHttpMessageConverter;
import org.springframework.security.oauth2.client.AuthorizedClientServiceOAuth2AuthorizedClientManager;
import org.springframework.security.oauth2.client.ClientCredentialsOAuth2AuthorizedClientProvider;
import org.springframework.security.oauth2.client.InMemoryOAuth2AuthorizedClientService;
import org.springframework.security.oauth2.client.OAuth2AuthorizeRequest;
import org.springframework.security.oauth2.client.OAuth2AuthorizedClient;
import org.springframework.security.oauth2.client.endpoint.RestClientClientCredentialsTokenResponseClient;
import org.springframework.security.oauth2.client.http.OAuth2ErrorResponseErrorHandler;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.core.OAuth2AuthorizationException;
import org.springframework.security.oauth2.core.http.converter.OAuth2AccessTokenResponseHttpMessageConverter;
import org.springframework.web.client.RestClient;

/** Signs this service in at Keycloak with its own client and adds the token to each call. Tokens are kept until they expire. */
public class ServiceIdentity implements ClientHttpRequestInterceptor {
    private final AuthorizedClientServiceOAuth2AuthorizedClientManager clients;
    private final OAuth2AuthorizeRequest request;

    public ServiceIdentity(ClientRegistrationRepository registrations, String registration, Duration timeout) {
        SimpleClientHttpRequestFactory limited = new SimpleClientHttpRequestFactory();
        limited.setConnectTimeout(timeout);
        limited.setReadTimeout(timeout);
        RestClientClientCredentialsTokenResponseClient tokens = new RestClientClientCredentialsTokenResponseClient();
        tokens.setRestClient(RestClient.builder().requestFactory(limited)
                .configureMessageConverters(converters -> converters
                        .addCustomConverter(new FormHttpMessageConverter())
                        .addCustomConverter(new OAuth2AccessTokenResponseHttpMessageConverter()))
                .defaultStatusHandler(new OAuth2ErrorResponseErrorHandler()).build());
        ClientCredentialsOAuth2AuthorizedClientProvider provider = new ClientCredentialsOAuth2AuthorizedClientProvider();
        provider.setAccessTokenResponseClient(tokens);
        this.clients = new AuthorizedClientServiceOAuth2AuthorizedClientManager(registrations,
                new InMemoryOAuth2AuthorizedClientService(registrations));
        this.clients.setAuthorizedClientProvider(provider);
        this.request = OAuth2AuthorizeRequest.withClientRegistrationId(registration)
                .principal("opspilot-api").build();
    }

    /** @throws IOException when no token can be had, so callers treat it like any other failed call */
    @Override
    public ClientHttpResponse intercept(HttpRequest call, byte[] body, ClientHttpRequestExecution next)
            throws IOException {
        call.getHeaders().setBearerAuth(token());
        return next.execute(call, body);
    }

    private String token() throws IOException {
        try {
            return Optional.ofNullable(clients.authorize(request))
                    .orElseThrow(() -> new IOException("No sign-in is set up for the service call"))
                    .getAccessToken().getTokenValue();
        } catch (OAuth2AuthorizationException error) {
            throw new IOException("Could not sign in for the service call", error);
        }
    }
}
